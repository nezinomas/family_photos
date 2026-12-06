// Full-screen viewer over the gallery's filter: loads the shown photo and two neighbours;
// opening pushes ?rodyti=NNNN, so Back closes it (popstate is the one place it closes).
(() => {
  const dialog = document.querySelector("[data-viewer]");
  if (!dialog) return;

  const screen = dialog.querySelector(".viewer__screen");
  const stage = dialog.querySelector("[data-viewer-stage]");
  const image = document.createElement("img");
  image.className = "viewer__image";
  image.hidden = true;
  image.draggable = false; // a mouse swipe moves on instead of dragging the image
  stage.prepend(image);
  const missing = dialog.querySelector(".viewer__missing");
  const NOT_AVAILABLE = missing.textContent;
  const label = dialog.querySelector(".viewer__label");
  const number = dialog.querySelector(".viewer__number");
  const position = dialog.querySelector(".viewer__position");
  const flip = dialog.querySelector("[data-viewer-flip]");
  const page = dialog.querySelector("[data-viewer-page]");
  const steps = dialog.querySelectorAll("[data-viewer-step]");
  const SHOW = dialog.dataset.keyViewer;
  const SWIPE = 60; // px across before a swipe counts
  const ACROSS = 1.5; // a swipe goes this many times further across than up or down
  const EXPIRED = "expired"; // the session ended while the page was open

  let photos = null; // the list, fetched on first open
  let index = 0;
  let back = false; // the back side is shown
  let pushed = false; // this viewer added the history entry it stands on
  let opener = null;
  let wanted = ""; // the src the image should end up showing
  let fullscreen = false;

  const urlWith = (value) => {
    const url = new URL(location.href);
    if (value) url.searchParams.set(SHOW, value);
    else url.searchParams.delete(SHOW);
    return url.pathname + url.search + url.hash;
  };

  // the list, fetched once: a second tap while it loads waits for the same request,
  // and a tap after a failed one asks again
  let listing = null;
  const load = () => {
    listing ??= fetchList()
      .catch(() => null)
      .then((list) => {
        if (!list) listing = null;
        return list;
      });
    return listing;
  };

  const fetchList = async () => {
    const query = new URLSearchParams(location.search);
    query.delete(SHOW);
    const response = await fetch(`${dialog.dataset.list}?${query}`, {
      headers: { Accept: "application/json" },
      credentials: "same-origin",
    });
    const json = (response.headers.get("Content-Type") || "").includes("json");
    if (response.redirected || (response.ok && !json)) return EXPIRED;
    if (!response.ok) return null;
    photos = (await response.json()).photos;
    return photos;
  };

  // where "Open the photo page" returns to: the gallery as it is, at this tile; a
  // tile not loaded yet returns to the gallery loaded down to that tile's page
  const returnTo = (photo) => {
    const tile = `nuotrauka-${Number(photo.number)}`;
    if (dialog.dataset.return) return `${dialog.dataset.return.split("#")[0]}#${tile}`;
    const url = new URL(location.href);
    url.searchParams.delete(SHOW);
    if (!document.getElementById(tile)) {
      url.searchParams.delete(dialog.dataset.keyPage);
      url.searchParams.set(dialog.dataset.keyLoaded, Math.ceil((index + 1) / Number(dialog.dataset.pageSize)));
    }
    return `${url.pathname}${url.search}#${tile}`;
  };

  // the history entry under the viewer, without htmx's mark: Back to it must not make
  // htmx look for a page copy it never keeps (historyCacheSize 0) and reload
  const plainState = () => {
    const state = { ...(history.state || {}) };
    delete state.htmx;
    delete state.viewer;
    return state;
  };

  const preload = (photo) => {
    if (photo) new Image().src = photo.front;
  };

  const show = () => {
    const photo = photos[index];
    const src = back && photo.back ? photo.back : photo.front;
    wanted = src;
    stage.classList.add("viewer__stage--loading");
    missing.textContent = NOT_AVAILABLE;
    page.hidden = false;
    if (!label.textContent) {
      // nothing shown yet (just opened): name the dialog at once
      label.textContent = photo.label;
      number.textContent = photo.label === photo.number ? "" : photo.number;
    }
    const next = new Image();
    next.decoding = "async";
    const at = index;
    // the words and the link change with the image, so they always name what is shown
    const settle = (loaded) => {
      if (wanted !== src) return; // the viewer moved on meanwhile
      if (loaded) image.src = src;
      else image.removeAttribute("src");
      image.alt = dialog.dataset.alt.replace("%(label)s", photo.number);
      image.hidden = !loaded;
      missing.hidden = loaded;
      label.textContent = photo.label;
      number.textContent = photo.label === photo.number ? "" : photo.number;
      position.textContent = dialog.dataset.position
        .replace("%(n)s", at + 1)
        .replace("%(total)s", photos.length);
      const join = photo.page.includes("?") ? "&" : "?";
      page.href = `${photo.page}${join}${dialog.dataset.keyNext}=${encodeURIComponent(returnTo(photo))}`;
      stage.classList.remove("viewer__stage--loading");
    };
    next.onload = () => settle(true);
    next.onerror = () => settle(false);
    next.src = src;

    flip.hidden = !photo.back;
    flip.setAttribute("aria-pressed", String(back));
    steps[0].disabled = index === 0;
    steps[1].disabled = index === photos.length - 1;
    preload(photos[index - 1]);
    preload(photos[index + 1]);
  };

  const go = (step) => {
    const to = index + step;
    if (!photos || to < 0 || to >= photos.length) return;
    index = to;
    back = false;
    history.replaceState(history.state, "", urlWith(photos[index].number));
    show();
  };

  const turn = () => {
    if (!photos || !photos[index].back) return;
    back = !back;
    show();
  };

  const enterFullscreen = () => {
    if (!screen.requestFullscreen || document.fullscreenElement) return;
    screen.requestFullscreen().catch(() => {});
  };

  const open = async (at, button) => {
    if (dialog.open) return;
    opener = button;
    const list = await load();
    if (list === EXPIRED) {
      // the page itself goes to log in; ?rodyti in its next opens this photo after
      const target = at ? String(at) : "";
      history.replaceState(plainState(), "", urlWith(target));
      location.reload();
      return;
    }
    if (!list) {
      failed();
      return;
    }
    const found = at ? list.findIndex((photo) => Number(photo.number) === at) : 0;
    if (found < 0 || !list.length) {
      history.replaceState(plainState(), "", urlWith(""));
      return;
    }
    index = found;
    back = false;
    if (history.state && history.state.viewer) {
      // this entry is one the viewer pushed before the page was reloaded
      history.replaceState(history.state, "", urlWith(list[index].number));
    } else {
      // the entry without the viewer stays under it, so Back always closes it
      history.replaceState(plainState(), "", urlWith(""));
      history.pushState({ viewer: true }, "", urlWith(list[index].number));
    }
    pushed = true;
    show();
    dialog.showModal();
    if (button) enterFullscreen(); // only after a tap or key press
  };

  // the list did not come (no connection, a server error): say so in the viewer;
  // the next tap asks again
  const failed = () => {
    missing.textContent = dialog.dataset.failed;
    missing.hidden = false;
    image.hidden = true;
    flip.hidden = true;
    page.hidden = true;
    steps.forEach((button) => (button.disabled = true));
    dialog.showModal();
  };

  const hide = () => {
    pushed = false;
    if (document.fullscreenElement) document.exitFullscreen().catch(() => {});
    if (dialog.open) dialog.close();
    wanted = "";
    // the next open shows nothing of this photo while its own loads
    image.hidden = true;
    image.removeAttribute("src");
    missing.hidden = true;
    label.textContent = "";
    number.textContent = "";
    position.textContent = "";
    if (opener && opener.isConnected) opener.focus();
  };

  // every way to close comes here; a pushed entry is left by Back, so popstate hides
  const close = () => {
    if (pushed) {
      pushed = false; // a second close before popstate must not go back twice
      history.back();
    }
    else {
      history.replaceState(plainState(), "", urlWith(""));
      hide();
    }
  };

  window.addEventListener("popstate", () => {
    if (dialog.open || pushed) hide();
    else if (history.state && history.state.viewer) {
      // Forward onto the viewer's entry opens it again
      open(Number(new URLSearchParams(location.search).get(SHOW)), null);
    }
  });

  // the browser may close the dialog itself (Esc or Android Back with no tap on the
  // page yet skips "cancel"): leave the viewer's entry the same way
  dialog.addEventListener("close", () => {
    if (pushed) history.back();
  });

  document.addEventListener("click", (event) => {
    const button = event.target.closest("[data-viewer-open]");
    if (!button) return;
    open(Number(button.dataset.viewerOpen) || 0, button);
  });

  dialog.querySelector("[data-viewer-close]").addEventListener("click", close);
  steps.forEach((button) =>
    button.addEventListener("click", () => go(Number(button.dataset.viewerStep))),
  );
  flip.addEventListener("click", turn);

  // Esc: the dialog's own cancel, closed through history like the button
  dialog.addEventListener("cancel", (event) => {
    event.preventDefault();
    close();
  });

  // on the document: a click on the photo leaves focus outside the dialog's buttons
  document.addEventListener("keydown", (event) => {
    if (!dialog.open) return;
    if (event.ctrlKey || event.altKey || event.metaKey || event.shiftKey) return;
    if (event.key === "ArrowLeft") go(-1);
    else if (event.key === "ArrowRight") go(1);
    else if (event.key === "f" || event.key === "F") turn();
    else return;
    event.preventDefault();
  });

  // leaving full screen (the first Esc, Android's Back) closes the viewer too
  document.addEventListener("fullscreenchange", () => {
    if (document.fullscreenElement === screen) fullscreen = true;
    else if (fullscreen) {
      fullscreen = false;
      if (dialog.open) close();
    }
  });

  // swipe: one finger, mostly across, and not while the page is pinch-zoomed
  const down = new Map();
  let pinched = false; // a second finger came down since the first
  stage.addEventListener("pointerdown", (event) => {
    down.set(event.pointerId, [event.clientX, event.clientY]);
    if (down.size > 1) pinched = true;
  });
  const lift = (event) => {
    const start = down.get(event.pointerId);
    down.delete(event.pointerId);
    const was = pinched;
    if (!down.size) pinched = false;
    if (!start || was || event.type === "pointercancel") return;
    if (window.visualViewport && window.visualViewport.scale > 1) return;
    const dx = event.clientX - start[0];
    const dy = event.clientY - start[1];
    if (Math.abs(dx) >= SWIPE && Math.abs(dx) > Math.abs(dy) * ACROSS) go(dx < 0 ? 1 : -1);
  };
  stage.addEventListener("pointerup", lift);
  stage.addEventListener("pointercancel", lift);

  // a shared link, or the login's next, opens the viewer at that photo
  const shown = Number(new URLSearchParams(location.search).get(SHOW));
  if (shown) open(shown, null);
})();
