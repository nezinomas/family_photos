// Copies an invite or login link with one press and says so on the button for a
// moment. Where the clipboard is refused, the link is selected and the button asks
// for Ctrl+C instead.
document.querySelectorAll("[data-copy]").forEach((box) => {
  const field = box.querySelector("input");
  const button = box.querySelector("[data-copy-button]");
  if (!field || !button) return;

  const label = button.textContent;
  let timer;

  // Says on the button for a moment what happened; green only when it copied.
  const say = (text, copied) => {
    button.textContent = text;
    button.classList.toggle("copy-link__button--done", copied);
    clearTimeout(timer);
    timer = setTimeout(() => {
      button.textContent = label;
      button.classList.remove("copy-link__button--done");
    }, 2500);
  };

  button.hidden = false;
  field.addEventListener("focus", () => field.select());
  button.addEventListener("click", async () => {
    try {
      await navigator.clipboard.writeText(field.value);
      say(button.dataset.done, true);
    } catch {
      field.focus();
      field.select();
      if (document.execCommand("copy")) say(button.dataset.done, true);
      else say(button.dataset.byHand, false);
    }
  });
});
