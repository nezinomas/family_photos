// The person rows on the photo form: "Add a person" copies the blank row, "Remove"
// drops a row. The rows are numbered from 0 again each time and TOTAL_FORMS follows,
// so the formset reads them as typed; a row gone from the form is a tag gone.
document.querySelectorAll("[data-tag-rows]").forEach((fieldset) => {
  const list = fieldset.querySelector("[data-tag-list]");
  const blank = fieldset.querySelector("[data-tag-blank]");
  const add = fieldset.querySelector("[data-tag-add]");
  const total = fieldset.querySelector('input[name$="-TOTAL_FORMS"]');
  const prefix = total.name.slice(0, -"-TOTAL_FORMS".length);
  const numbered = new RegExp(`${prefix}-(\\d+|__prefix__)-`);

  const renumber = () => {
    const rows = list.querySelectorAll("[data-tag-row]");
    rows.forEach((row, i) => {
      row.querySelectorAll("[name], [id], [for]").forEach((el) => {
        for (const attr of ["name", "id", "for"]) {
          const value = el.getAttribute(attr);
          if (value) el.setAttribute(attr, value.replace(numbered, `${prefix}-${i}-`));
        }
      });
    });
    total.value = rows.length;
    showWhere();
  };

  // "Where in the photo" only helps once two people share it: until a second name
  // is written (or a note already is), the field stays out of the way.
  const showWhere = () => {
    const filled = (suffix) =>
      [...list.querySelectorAll(`input[name$="${suffix}"]`)].filter((input) => input.value.trim());
    const single = filled("-name").length < 2 && filled("-position_note").length === 0;
    fieldset.toggleAttribute("data-single", single);
  };
  list.addEventListener("input", showWhere);

  list.addEventListener("click", (event) => {
    const remove = event.target.closest("[data-tag-remove]");
    if (!remove) return;
    const row = remove.closest("[data-tag-row]");
    if (list.querySelectorAll("[data-tag-row]").length > 1) {
      row.remove();
    } else {
      // the last row stays, emptied, so there is always one to write in
      row.querySelectorAll("input").forEach((input) => {
        input.value = "";
        input.removeAttribute("aria-invalid");
        input.removeAttribute("aria-describedby");
      });
      row.querySelectorAll(".field__error").forEach((error) => error.remove());
      row.querySelectorAll(".field--error").forEach((field) => field.classList.remove("field--error"));
    }
    renumber();
    add.focus();
  });

  add.addEventListener("click", () => {
    list.append(blank.content.cloneNode(true));
    renumber();
    const row = list.lastElementChild;
    row.querySelector("[data-tag-remove]").hidden = false;
    row.querySelector("input").focus();
  });

  fieldset.querySelectorAll("[data-tag-add], [data-tag-remove]").forEach((button) => {
    button.hidden = false;
  });
  showWhere();
});
