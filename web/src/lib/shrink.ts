/** Longest side of a page picture before it is sent (ARCHITECTURE 4.6). */
const LONGEST = 2200;

/** A photo is turned upright and made smaller. A screenshot and a PDF go as they are. */
export async function shrink(file: Blob): Promise<Blob> {
  if (!file.type.startsWith("image/") || file.type === "image/png") return file;
  let picture: ImageBitmap;
  try {
    picture = await createImageBitmap(file, { imageOrientation: "from-image" });
  } catch {
    return file; // the server says what is wrong with it
  }
  const scale = Math.min(1, LONGEST / Math.max(picture.width, picture.height));
  if (scale === 1 && file.size < 1_500_000) return file;
  const canvas = Object.assign(document.createElement("canvas"), {
    width: Math.round(picture.width * scale), height: Math.round(picture.height * scale) });
  canvas.getContext("2d")!.drawImage(picture, 0, 0, canvas.width, canvas.height);
  picture.close();
  return new Promise((done) => canvas.toBlob((smaller) => done(smaller ?? file), "image/jpeg", 0.85));
}
