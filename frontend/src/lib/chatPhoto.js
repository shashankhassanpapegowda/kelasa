const MAX_EDGE = 1280;
const MAX_BYTES = 2 * 1024 * 1024;

const allowed = (file) => file && (file.type === "image/jpeg" || file.type === "image/jpg" || file.type === "image/png");

/** Fit a JPG or PNG inside 1280px on the long edge. Does not crop to a square. */
export function resizeChatPhoto(file) {
  if (!allowed(file)) return Promise.reject(new Error("Use a JPG or PNG photo"));
  return new Promise((resolve, reject) => {
    const img = new Image();
    img.onload = () => {
      const scale = Math.min(1, MAX_EDGE / Math.max(img.width, img.height, 1));
      const width = Math.max(1, Math.round(img.width * scale));
      const height = Math.max(1, Math.round(img.height * scale));
      const canvas = document.createElement("canvas");
      canvas.width = width;
      canvas.height = height;
      canvas.getContext("2d").drawImage(img, 0, 0, width, height);
      URL.revokeObjectURL(img.src);
      const url = canvas.toDataURL("image/jpeg", 0.8);
      const bytes = Math.ceil((url.split(",")[1] || "").length * 3 / 4);
      if (bytes > MAX_BYTES) reject(new Error("Photo is still over 2 MB"));
      else resolve(url);
    };
    img.onerror = () => {
      URL.revokeObjectURL(img.src);
      reject(new Error("Could not read that image"));
    };
    img.src = URL.createObjectURL(file);
  });
}
