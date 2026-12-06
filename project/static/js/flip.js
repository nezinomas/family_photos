// Turns a photo over to show its scanned back, and back again: by clicking the photo
// or the labelled button under it, which shows once this script runs.
document.querySelectorAll("[data-flip]").forEach((flip) => {
  const card = flip.querySelector(".flip__card");
  const turn = flip.querySelector("[data-flip-turn]");
  if (!card) return;

  const toggle = () => {
    const flipped = card.getAttribute("aria-pressed") !== "true";
    card.setAttribute("aria-pressed", String(flipped));
  };

  card.addEventListener("click", toggle);
  if (turn) {
    turn.hidden = false;
    turn.addEventListener("click", toggle);
  }
});
