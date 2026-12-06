// The upload page's drop zone: files dropped anywhere on the page or chosen with
// "Choose files" gather in one list, paired by name as the server pairs them
// (services/upload_pairing.py): name_front.jpg and name_back.jpg are one photo, a
// file with neither word a front alone. Each photo shows its sides as thumbnails,
// and what the server would refuse by name, size or count says so before anything
// is sent; whether a file is a photo at all only the server tells, from its
// content. The list is put back into the file input, so the form sends exactly
// what is shown. Without this script, or in a browser that cannot set a file
// input's files, the input stays a plain multiple chooser and the server pairs.
document.querySelectorAll("[data-drop]").forEach((drop) => {
  const form = drop.closest("form");
  const input = drop.querySelector("[data-drop-input]");
  const list = drop.querySelector("[data-drop-list]");
  const count = drop.querySelector("[data-drop-count]");
  const submit = form.querySelector("[data-drop-submit]");
  const text = drop.dataset;
  const maxFiles = Number(text.maxFiles);
  const maxBytes = Number(text.maxBytes);
  const maxTotal = Number(text.maxTotal);
  const SIDE = /^(?:(.*?)[ ._-]+)?(front|back)$/i;
  const THUMB = 160;

  try {
    new DataTransfer(); // Safari before 14.1 has the name but not the constructor
  } catch {
    return;
  }
  drop.classList.add("drop--ready");
  let files = [];
  let sending = false;
  const thumbs = new WeakMap(); // each file decoded once, however often the list changes

  const side = (name) => {
    const dot = name.lastIndexOf(".");
    const stem = (dot >= 0 ? name.slice(0, dot) : name).normalize("NFC").toLowerCase();
    const match = stem.match(SIDE);
    return match ? [match[1] || "", match[2].toLowerCase()] : [stem, "front"];
  };

  // the photos in name order: {front, back, all, error}
  const photos = () => {
    const byKey = new Map();
    for (const file of files) {
      const [key, which] = side(file.name);
      if (!byKey.has(key)) byKey.set(key, { front: [], back: [] });
      byKey.get(key)[which].push(file);
    }
    return [...byKey.keys()].sort().map((key) => {
      const { front, back } = byKey.get(key);
      const all = [...front, ...back];
      let error = "";
      if (front.length > 1 || back.length > 1) error = text.textTwice;
      else if (!front.length) error = text.textNoFront;
      else if (all.some((file) => file.size > maxBytes)) error = text.textTooBig;
      return { front: front[0], back: back[0], all, error };
    });
  };

  const preview = (file) => {
    if (thumbs.has(file)) return thumbs.get(file);
    const canvas = document.createElement("canvas");
    const shown =
      typeof createImageBitmap === "function"
        ? createImageBitmap(file).then((bitmap) => {
            const scale = Math.min(1, THUMB / Math.max(bitmap.width, bitmap.height));
            canvas.width = Math.round(bitmap.width * scale);
            canvas.height = Math.round(bitmap.height * scale);
            canvas.getContext("2d").drawImage(bitmap, 0, 0, canvas.width, canvas.height);
            bitmap.close();
            return canvas;
          })
        : Promise.reject(new Error("no createImageBitmap"));
    // a HEIC most browsers cannot show; the server reads it all the same
    const done = shown.catch(() => null);
    thumbs.set(file, done);
    return done;
  };

  const thumb = (file, missing) => {
    const box = document.createElement("span");
    box.className = "drop__thumb drop__thumb--empty";
    if (!file) {
      box.textContent = missing;
      return box;
    }
    box.textContent = text.textNoPreview;
    // a canvas, not an object URL: the page's policy allows no blob: images
    preview(file).then((canvas) => {
      if (!canvas) return;
      const copy = document.createElement("canvas");
      copy.width = canvas.width;
      copy.height = canvas.height;
      copy.getContext("2d").drawImage(canvas, 0, 0);
      box.classList.remove("drop__thumb--empty");
      box.replaceChildren(copy);
    });
    return box;
  };

  const row = (photo, index) => {
    const item = document.createElement("li");
    item.className = "drop__row";
    if (photo.error) item.classList.add("drop__row--error");

    const sides = document.createElement("span");
    sides.className = "drop__sides";
    sides.append(thumb(photo.front, text.textMissingFront), thumb(photo.back, text.textNoBack));

    const about = document.createElement("span");
    about.className = "drop__about";
    const names = document.createElement("span");
    names.className = "drop__names";
    names.textContent = photo.all.map((file) => file.name).join(" + ");
    const status = document.createElement("span");
    status.className = "drop__status";
    status.textContent = photo.error || text.textReady;
    about.append(names, status);

    const remove = document.createElement("button");
    remove.type = "button";
    remove.className = "button button--quiet button--small";
    remove.textContent = text.textRemove;
    remove.setAttribute("aria-label", `${text.textRemove}: ${names.textContent}`);
    remove.addEventListener("click", () => {
      files = files.filter((file) => !photo.all.includes(file));
      update();
      // keyboard and screen reader users stay where they were in the list
      const buttons = list.querySelectorAll("button");
      (buttons[Math.min(index, buttons.length - 1)] || count).focus();
    });

    item.append(sides, about, remove);
    return item;
  };

  const update = () => {
    const transfer = new DataTransfer();
    files.forEach((file) => transfer.items.add(file));
    input.files = transfer.files;

    const shown = photos();
    list.replaceChildren(...shown.map(row));
    const ready = shown.filter((photo) => !photo.error).length;
    const total = files.reduce((sum, file) => sum + file.size, 0);
    let refusal = "";
    if (files.length > maxFiles) refusal = text.textTooMany;
    else if (total > maxTotal) refusal = text.textTooLarge;
    else if (ready < shown.length) refusal = text.textFix;
    const parts = [];
    if (ready && files.length <= maxFiles) parts.push(text.textCount.replace("{count}", ready));
    if (refusal) parts.push(refusal);
    count.textContent = parts.join(" ");
    count.classList.toggle("field__error", Boolean(refusal));
    drop.classList.toggle("drop--error", Boolean(refusal));
    submit.disabled = sending || Boolean(refusal);
  };

  // a file of the same name replaces the one chosen before
  const add = (chosen) => {
    if (sending) return;
    const names = new Set(chosen.map((file) => file.name));
    files = [...files.filter((file) => !names.has(file.name)), ...chosen];
    update();
  };

  input.addEventListener("change", () => add([...input.files]));

  // anywhere on the page but the single front and back choosers: a photo dropped
  // beside the zone would otherwise open in the browser and leave the page
  const ours = (event) =>
    [...(event.dataTransfer?.types || [])].includes("Files") &&
    !(event.target.matches?.('input[type="file"]') && event.target !== input);
  let over = 0;
  document.addEventListener("dragenter", (event) => {
    if (!ours(event)) return;
    over += 1;
    drop.classList.add("drop--over");
  });
  document.addEventListener("dragleave", () => {
    over = Math.max(0, over - 1);
    if (!over) drop.classList.remove("drop--over");
  });
  document.addEventListener("dragover", (event) => {
    if (ours(event)) event.preventDefault();
  });
  document.addEventListener("drop", (event) => {
    over = 0;
    drop.classList.remove("drop--over");
    if (!ours(event)) return;
    event.preventDefault();
    add([...event.dataTransfer.files]);
  });

  const label = submit.textContent;
  form.addEventListener("submit", () => {
    // a long wait for several big files: say it is working and send once
    sending = true;
    submit.textContent = text.textSending;
    queueMicrotask(() => (submit.disabled = true));
  });
  // back from the next page, the browser may show this one as it was left
  window.addEventListener("pageshow", (event) => {
    if (!event.persisted) return;
    sending = false;
    submit.textContent = label;
    update();
  });
});
