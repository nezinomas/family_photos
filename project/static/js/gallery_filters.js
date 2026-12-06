// Opens and closes the phone's folded filters (filters.css folds them before paint)
// and scrolls the chosen decade's chip into view in the sideways strip.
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
