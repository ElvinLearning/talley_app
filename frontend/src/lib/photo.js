/** Shrink a phone photo to a JPEG under the upload limit before sending it. */
export async function preparePhoto(file, label = 'photo') {
  if (!file?.size) throw new Error(`Choose a ${label}.`)
  if (file.size > 35 * 1024 * 1024) throw new Error('Choose a photo smaller than 35 MB.')
  const url = URL.createObjectURL(file)
  try {
    const image = new Image()
    image.src = url
    await image.decode()
    const scale = Math.min(1, 2400 / Math.max(image.naturalWidth, image.naturalHeight))
    const canvas = document.createElement('canvas')
    canvas.width = Math.max(1, Math.round(image.naturalWidth * scale))
    canvas.height = Math.max(1, Math.round(image.naturalHeight * scale))
    const context = canvas.getContext('2d')
    context.fillStyle = 'white'
    context.fillRect(0, 0, canvas.width, canvas.height)
    context.drawImage(image, 0, 0, canvas.width, canvas.height)
    const blob = await new Promise(resolve => canvas.toBlob(resolve, 'image/jpeg', 0.88))
    if (!blob) throw new Error()
    return blob
  } catch { throw new Error('This photo could not be opened. Choose a JPEG or PNG, or take a new photo.') }
  finally { URL.revokeObjectURL(url) }
}
