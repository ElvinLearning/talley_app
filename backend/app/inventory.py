"""Office-only materials inventory, append-only movements and supplier quote history."""
import sqlite3
from contextlib import closing
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, ROUND_HALF_UP
from typing import Literal
from uuid import UUID
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import Field, model_validator

from .auth import admin
from .db import connect
from .estimating import StrictModel
from .material_forecast import forecast
from .workflow import now

ZONE = ZoneInfo("America/New_York")


def inventory_office(user=Depends(admin)):
    if user.get("demo_access"):
        raise HTTPException(403, "Sign in as an office administrator to use inventory.")
    return user


router = APIRouter(prefix="/api/inventory", dependencies=[Depends(inventory_office)])


class ItemFields(StrictModel):
    name: str = Field(min_length=1, max_length=120)
    storage: str = Field(default="", max_length=120)
    reorder_point: Decimal = Field(default=0, ge=0, le=1000000, decimal_places=3)
    archived: bool = False


class NewItem(ItemFields):
    sku: str = Field(min_length=1, max_length=32, pattern=r"^[A-Za-z0-9][A-Za-z0-9_.-]*$")
    unit: str = Field(min_length=1, max_length=30)


class Movement(StrictModel):
    request_key: UUID
    kind: Literal["receive", "issue", "return", "count"]
    quantity: Decimal = Field(ge=0, le=1000000, decimal_places=3)
    job_id: int | None = Field(default=None, gt=0)
    expected_on_hand_milli: int | None = Field(default=None, ge=0)
    note: str = Field(min_length=1, max_length=300)


class Quote(StrictModel):
    supplier: str = Field(min_length=1, max_length=120)
    observed_on: date
    unit_cost: Decimal | None = Field(default=None, gt=0, le=1000000, decimal_places=2)
    quote_total: Decimal | None = Field(default=None, gt=0, le=1000000, decimal_places=2)
    quote_quantity: Decimal | None = Field(default=None, gt=0, le=1000000, decimal_places=3)
    reference: str = Field(min_length=1, max_length=300)

    @model_validator(mode="after")
    def exactly_one_basis(self):
        if self.unit_cost is None and self.quote_total is not None and self.quote_quantity is not None:
            return self
        if self.unit_cost is not None and self.quote_total is None and self.quote_quantity is None:
            return self
        raise ValueError("Enter a per-unit price, or a quote total and the quantity it covers.")


def milli(value):
    return int(value * 1000)


def fetch_item(conn, item_id):
    row = conn.execute("SELECT * FROM inventory_items WHERE id=?", (item_id,)).fetchone()
    if not row:
        raise HTTPException(404, "Material not found.")
    return dict(row)


def balance(conn, item_id):
    row = conn.execute("SELECT balance_milli FROM inventory_moves WHERE item_id=? ORDER BY id DESC LIMIT 1",
                       (item_id,)).fetchone()
    return row[0] if row else 0


@router.get("")
def dashboard():
    cutoff = (datetime.now(timezone.utc)-timedelta(days=30)).isoformat()
    with closing(connect()) as conn:
        conn.execute("BEGIN")
        items = [dict(r) for r in conn.execute("""SELECT i.*,
          COALESCE((SELECT balance_milli FROM inventory_moves m WHERE m.item_id=i.id ORDER BY m.id DESC LIMIT 1), 0) on_hand_milli,
          (SELECT count(DISTINCT substr(m.created_at, 1, 10)) FROM inventory_moves m
           WHERE m.item_id=i.id AND m.kind='issue' AND m.created_at>=?) issue_days,
          COALESCE((SELECT -sum(delta_milli) FROM inventory_moves m WHERE m.item_id=i.id
                    AND kind IN ('issue','return') AND m.created_at>=?),0) usage_milli,
          (SELECT unit_cents FROM inventory_quotes q WHERE q.item_id=i.id ORDER BY q.observed_on DESC,q.id DESC LIMIT 1) last_quote_cents
          FROM inventory_items i ORDER BY archived, name COLLATE NOCASE, id""", (cutoff, cutoff))]
        moves = [dict(r) for r in conn.execute("""SELECT m.id,m.item_id,i.name,i.unit,m.kind,m.delta_milli,m.balance_milli,
            m.note,m.created_at,m.job_id,j.name job_name,u.name actor FROM inventory_moves m
            JOIN inventory_items i ON m.item_id=i.id JOIN users u ON u.id=m.actor_id
            LEFT JOIN jobs j ON j.id=m.job_id ORDER BY m.id DESC LIMIT 20""")]
        jobs = [dict(r) for r in conn.execute("SELECT id,name,status FROM jobs ORDER BY name COLLATE NOCASE")]
    active = [row for row in items if not row["archived"]]
    for row in active:
        row["low_stock"] = row["on_hand_milli"] <= row["reorder_milli"]
        used = row["usage_milli"]
        row["days_cover"] = round(30*row["on_hand_milli"]/used, 1) if row["issue_days"] >= 2 and used > 0 else None
    return {"items": items, "recent_movements": moves, "jobs": jobs,
            "summary":{"active":len(active), "low":sum(r["low_stock"] for r in active),
                       "out":sum(r["on_hand_milli"] == 0 for r in active),
                       "quoted":sum(r["last_quote_cents"] is not None for r in active)}}


@router.post("/items", status_code=201)
def create_item(payload: NewItem):
    if payload.archived:
        raise HTTPException(422, "New materials start as active.")
    with closing(connect()) as conn, conn:
        try:
            row = conn.execute("""INSERT INTO inventory_items(sku,name,unit,storage,reorder_milli,created_at)
                 VALUES(?,?,?,?,?,?)""",(payload.sku.upper(),payload.name,payload.unit,payload.storage,
                                        milli(payload.reorder_point), now()))
        except sqlite3.IntegrityError:
            raise HTTPException(409, "That material SKU already exists.")
        return fetch_item(conn, row.lastrowid)


@router.patch("/items/{item_id}")
def edit_item(item_id: int, payload: ItemFields):
    with closing(connect()) as conn, conn:
        conn.execute("BEGIN IMMEDIATE")
        fetch_item(conn, item_id)
        if payload.archived and balance(conn, item_id) != 0:
            raise HTTPException(409, "A material must have zero stock before archiving.")
        conn.execute("UPDATE inventory_items SET name=?,storage=?,reorder_milli=?,archived=? WHERE id=?",
                     (payload.name,payload.storage,milli(payload.reorder_point),int(payload.archived),item_id))
        return fetch_item(conn,item_id)


@router.post("/items/{item_id}/movements", status_code=201)
def move(item_id: int, p: Movement, user=Depends(inventory_office)):
    key, quantity = str(p.request_key), milli(p.quantity)
    if p.kind in ("issue","return") and p.job_id is None:
        raise HTTPException(422, "Select the job for this issue or return.")
    if p.kind in ("receive","count") and p.job_id is not None:
        raise HTTPException(422, "Only job issues and returns can use a job.")
    if p.kind != "count" and (not quantity or p.expected_on_hand_milli is not None):
        raise HTTPException(422, "Enter a positive quantity.")
    with closing(connect()) as conn, conn:
        conn.execute("BEGIN IMMEDIATE")
        item = fetch_item(conn,item_id)
        existing = conn.execute("SELECT * FROM inventory_moves WHERE request_key=?",(key,)).fetchone()
        if existing:
            applied = existing["balance_milli"] if p.kind == "count" else abs(existing["delta_milli"])
            tally = existing["balance_milli"]-existing["delta_milli"] if p.kind == "count" else None
            if (existing["item_id"],existing["actor_id"],existing["kind"],existing["job_id"],existing["note"],applied,tally) != (
                    item_id,user["id"],p.kind,p.job_id,p.note,quantity,p.expected_on_hand_milli):
                raise HTTPException(409,"This retry does not match the saved stock movement.")
            return {"id":existing["id"],"balance_milli":existing["balance_milli"]}
        if item["archived"]:
            raise HTTPException(409, "Restore the material before recording a movement.")
        if p.job_id is not None and not conn.execute("SELECT 1 FROM jobs WHERE id=?",(p.job_id,)).fetchone():
            raise HTTPException(404, "Job not found.")
        start = balance(conn,item_id)
        if p.kind == "count" and start != p.expected_on_hand_milli:
            raise HTTPException(409,"Stock changed. Refresh the current balance before recording a count.")
        delta = {"receive":quantity, "issue":-quantity, "return":quantity, "count":quantity-start}[p.kind]
        if start + delta < 0:
            raise HTTPException(409, "Not enough material on hand.")
        net = None
        if p.job_id is not None:
            net = conn.execute("""SELECT COALESCE(-sum(delta_milli),0) FROM inventory_moves
                  WHERE item_id=? AND job_id=? AND kind IN ('issue','return')""",(item_id,p.job_id)).fetchone()[0]-delta
            if net < 0:
                raise HTTPException(409, "You can’t return more than this job has outstanding.")
        row = conn.execute("""INSERT INTO inventory_moves
             (item_id,actor_id,job_id,request_key,kind,delta_milli,job_net_milli,balance_milli,note,created_at)
             VALUES(?,?,?,?,?,?,?,?,?,?)""",(item_id,user["id"],p.job_id,key,p.kind,delta,net,start+delta,p.note,now()))
        return {"id":row.lastrowid,"balance_milli":start+delta}


@router.post("/items/{item_id}/quotes", status_code=201)
def record_quote(item_id: int, p: Quote, user=Depends(inventory_office)):
    if p.observed_on > datetime.now(ZONE).date():
        raise HTTPException(422, "A supplier quote cannot be dated in the future.")
    supplier_key = " ".join(p.supplier.lower().split())
    with closing(connect()) as conn, conn:
        conn.execute("BEGIN IMMEDIATE")
        item = fetch_item(conn,item_id)
        if item["archived"]:
            raise HTTPException(409,"Restore the material before adding a quote.")
        unit_price = p.unit_cost if p.unit_cost is not None else p.quote_total / p.quote_quantity
        cents = int((unit_price * 100).quantize(Decimal("1"), rounding=ROUND_HALF_UP))
        if not 0 < cents <= 100000000:
            raise HTTPException(422, "The per-unit price must be between $0.01 and $1,000,000.")
        reference = p.reference
        if p.quote_total is not None and p.quote_quantity != 1:
            reference += f" · USD {p.quote_total:.2f} for {p.quote_quantity.normalize():f} × {item['unit']}"
        existing = conn.execute("""SELECT id,unit_cents,reference FROM inventory_quotes
            WHERE item_id=? AND supplier_key=? AND observed_on=?""",(item_id,supplier_key,p.observed_on.isoformat())).fetchone()
        if existing:
            if existing["unit_cents"] == cents and existing["reference"] == reference:
                return {"id":existing["id"]}
            raise HTTPException(409,"A different quote is already recorded for this supplier and day.")
        row = conn.execute("""INSERT INTO inventory_quotes(item_id,actor_id,supplier,supplier_key,observed_on,unit_cents,reference)
            VALUES(?,?,?,?,?,?,?)""",(item_id,user["id"],p.supplier,supplier_key,p.observed_on.isoformat(),cents,reference))
        return {"id":row.lastrowid}


@router.get("/items/{item_id}/forecast")
def prediction(item_id: int, horizon: int = 30, supplier: str | None = Query(default=None,max_length=120)):
    if horizon not in (14, 30, 60):
        raise HTTPException(422, "Choose a 14-, 30-, or 60-day outlook.")
    today = datetime.now(ZONE).date()
    with closing(connect()) as conn:
        fetch_item(conn,item_id)
        sellers = [dict(r) for r in conn.execute("""SELECT supplier_key, min(supplier) supplier, max(observed_on) last_date
                FROM inventory_quotes WHERE item_id=? GROUP BY supplier_key ORDER BY last_date DESC, supplier""",(item_id,))]
        chosen = supplier if supplier is not None else sellers[0]["supplier_key"] if sellers else None
        if chosen is not None and not any(s["supplier_key"] == chosen for s in sellers):
            raise HTTPException(404,"Supplier not found for this material.")
        records = [dict(r) for r in conn.execute("""SELECT observed_on,unit_cents,reference FROM inventory_quotes
            WHERE item_id=? AND supplier_key=? AND observed_on>=? ORDER BY observed_on DESC LIMIT 24""",
            (item_id,chosen,(today-timedelta(days=365)).isoformat()))][::-1]
    return {"series":records,"supplier":chosen,"suppliers":sellers,"projection":forecast(records,today,horizon)}


@router.get("/items/{item_id}/movements")
def movement_history(item_id: int, before: int | None = Query(default=None, gt=0)):
    with closing(connect()) as conn:
        fetch_item(conn,item_id)
        rows = [dict(r) for r in conn.execute("""SELECT m.id,m.item_id,i.name,i.unit,m.kind,m.delta_milli,m.balance_milli,
            m.note,m.created_at,m.job_id,j.name job_name,u.name actor FROM inventory_moves m
            JOIN inventory_items i ON m.item_id=i.id JOIN users u ON u.id=m.actor_id
            LEFT JOIN jobs j ON j.id=m.job_id WHERE m.item_id=? AND (? IS NULL OR m.id<?)
            ORDER BY m.id DESC LIMIT 51""",(item_id,before,before))]
    return {"rows":rows[:50],"next_before":rows[49]["id"] if len(rows)>50 else None}
