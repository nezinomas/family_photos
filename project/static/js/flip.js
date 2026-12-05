// Turns a photo over to show its scanned back, and back again.
document.querySelectorAll("[data-flip] .flip__card").forEach((card) => {
  card.addEventListener("click", () => {
    const flipped = card.getAttribute("aria-pressed") !== "true";
    card.setAttribute("aria-pressed", String(flipped));
  });
});
