function bindGamePad(canvas, send, keyAt, onContact = () => {}) {
  const contacts = new Map();
  canvas.addEventListener("pointerdown", (event) => {
    if (event.pointerType !== "touch") return;
    onContact();
    const box = canvas.getBoundingClientRect();
    const key = keyAt([
      ((event.clientX - box.left) * 768) / box.width,
      ((event.clientY - box.top) * 768) / box.height,
    ]);
    if (!key) return;
    const alreadyHeld = [...contacts.values()].includes(key);
    contacts.set(event.pointerId, key);
    canvas.setPointerCapture(event.pointerId);
    if (!alreadyHeld) send({ keys_down: [key] });
  });
  function release(id) {
    const key = contacts.get(id);
    if (!key) return;
    contacts.delete(id);
    if (![...contacts.values()].includes(key)) send({ keys_up: [key] });
    if (canvas.hasPointerCapture(id)) canvas.releasePointerCapture(id);
  }
  for (const type of ["pointerup", "pointercancel", "lostpointercapture"]) {
    canvas.addEventListener(type, (event) => release(event.pointerId));
  }
  function clear() {
    for (const id of contacts.keys()) release(id);
  }
  window.addEventListener("blur", clear);
  return clear;
}
