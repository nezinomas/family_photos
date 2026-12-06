// On a phone the filters fold behind one "Filtrai" button, so the photos come
// first (filters.css folds them before the first paint); this opens and closes
// them. It also brings the chosen decade's chip into view in the strip, which
// scrolls sideways on a phone.
(() => {
  const toggle = document.querySelector(".filters-toggle");
  const form = document.getElementById("filters");
  const phone = window.matchMedia("(max-width: 47.5rem)");

  if (toggle && form) {
    const shown = () => getComputedStyle(form).display !== "none";
    const mark = () => toggle.setAttribute("aria-expanded", String(shown()));
    mark();
    phone.addEventListener("change", mark);
    toggle.addEventListener("click", () => {
      const open = !shown();
      form.classList.toggle("filters--open", open);
      form.classList.toggle("filters--closed", !open);
      mark();
      if (open) form.scrollIntoView({ block: "nearest" });
    });
  }

  const strip = document.querySelector(".decades");
  const chip = strip?.querySelector("[aria-current]");
  if (chip && phone.matches) {
    strip.scrollLeft = chip.offsetLeft - (strip.clientWidth - chip.offsetWidth) / 2;
  }
})();
