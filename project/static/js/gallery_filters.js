// Opens and closes the phone's folded filters (filters.css folds them before paint)
// and scrolls the chosen decade's chip into view in the sideways strip. Which layout
// is on is read from the page itself, so the phone width lives only in the CSS.
(() => {
  const toggle = document.querySelector(".filters-toggle");
  const form = document.getElementById("filters");

  if (toggle && form) {
    const shown = () => getComputedStyle(form).display !== "none";
    const mark = () => toggle.setAttribute("aria-expanded", String(shown()));
    mark();
    // the form folds or unfolds when the width crosses the phone's
    new ResizeObserver(mark).observe(form);
    toggle.addEventListener("click", () => {
      const open = !shown();
      form.classList.toggle("filters--open", open);
      form.classList.toggle("filters--closed", !open);
      mark();
      if (open) form.scrollIntoView({ block: "nearest" });
    });
  }

  // only the phone's strip runs sideways past its own width
  const strip = document.querySelector(".decades");
  const chip = strip?.querySelector("[aria-current]");
  if (chip && strip.scrollWidth > strip.clientWidth) {
    strip.scrollLeft = chip.offsetLeft - (strip.clientWidth - chip.offsetWidth) / 2;
  }
})();
