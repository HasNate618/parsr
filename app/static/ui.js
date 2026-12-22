/* docparse UI: a job rail, a reading sheet, and nothing else. */

(() => {
  "use strict";

  const ENGINE_LABELS = {
    parse: "Cohere Parse",
    pymupdf: "PyMuPDF fallback",
    failed: "not read",
    mammoth: "mammoth",
    "python-docx": "python-docx",
    "python-pptx": "python-pptx",
    trafilatura: "trafilatura",
    "html-fallback": "HTML text",
    text: "plain text",
    csv: "CSV",
    "cohere-transcribe": "Cohere Transcribe",
  };

  const rail = document.getElementById("rail");
  const jobsList = document.getElementById("jobs");
  const railEmpty = document.getElementById("rail-empty");
  const sheet = document.getElementById("sheet");
  const docHead = document.getElementById("doc-head");
  const docName = document.getElementById("doc-name");
  const docMeta = document.getElementById("doc-meta");
  const docBody = document.getElementById("doc");
  const copyButton = document.getElementById("copy");
  const deleteButton = document.getElementById("delete");
  const downloadLink = document.getElementById("download");
  const fileInput = document.getElementById("file");
  const dropZone = document.getElementById("drop");
  const dropLabel = dropZone.querySelector(".drop-lead");
  const keysOverlay = document.getElementById("keys");
  const backButton = document.getElementById("back");
  const audioPanel = document.getElementById("audio-panel");
  const audioName = document.getElementById("audio-name");
  const audioGo = document.getElementById("audio-go");
  const audioCancel = document.getElementById("audio-cancel");
  const DROP_LABEL = dropLabel.textContent;
  const narrow = window.matchMedia("(max-width: 900px)");

  let activeId = sheet.dataset.initialJob || "";
  let activeJob = null;
  let activeMarkdown = "";
  let pollTimer = 0;
  let dragDepth = 0;
  let pendingAudio = null;

  /* Pasted text is capped: past this, save it as a file and drop it in. */
  const PASTE_LIMIT = 1024 * 1024;

  if (window.marked) {
    const renderer = new marked.Renderer();
    /* Parse can emit raw HTML; the sheet renders markdown only. */
    renderer.html = () => "";
    /* Embedded images are not extracted, so a link to one is a dead end and a
       navigation away from the document. Parse's alt text describes the image,
       which is worth keeping, so it becomes a caption. */
    renderer.image = (token) =>
      token.text ? `<span class="figure">${escapeHtml(token.text)}</span>` : "";
    marked.use({ renderer, gfm: true });
  }

  async function fetchJson(path, options) {
    const response = await fetch(path, options);
    if (!response.ok) {
      const body = await response.json().catch(() => ({}));
      throw new Error(body.detail || `Request failed (${response.status})`);
    }
    return response.json();
  }

  /* Narrow screens show the list or the document, never both. */
  function setView(view) {
    if (narrow.matches) document.body.dataset.view = view;
    else delete document.body.dataset.view;
  }

  function engineLabel(engine) {
    return ENGINE_LABELS[engine] || engine || "unknown engine";
  }

  function seconds(job) {
    if (job.elapsed_seconds == null) return "";
    return job.elapsed_seconds < 1 ? "under a second" : `${job.elapsed_seconds}s`;
  }

  function pageWord(count) {
    return count === 1 ? "1 page" : `${count} pages`;
  }

  function stamp(job) {
    const when = new Date(job.created_at * 1000);
    const date = when.toLocaleDateString(undefined, { day: "numeric", month: "short" });
    const time = when.toLocaleTimeString(undefined, { hour: "2-digit", minute: "2-digit" });
    return `${date}, ${time}`;
  }

  function stateText(job) {
    if (job.status === "processing") {
      const running = Math.max(0, Math.round(Date.now() / 1000 - job.created_at));
      return `working, ${running}s`;
    }
    if (job.status === "failed") {
      return "failed";
    }
    const time = seconds(job);
    if (job.engine === "parse" && job.pages_total) {
      return time ? `${pageWord(job.pages_total)}, ${time}` : pageWord(job.pages_total);
    }
    return time ? `${engineLabel(job.engine)}, ${time}` : engineLabel(job.engine);
  }

  function metaSentence(job) {
    const time = seconds(job);
    if (job.engine === "parse" && job.pages_total) {
      const parts = [pageWord(job.pages_total)];
      if (job.pages_parse) parts.push(`${job.pages_parse} read by Cohere Parse`);
      if (job.pages_pymupdf) parts.push(`${job.pages_pymupdf} by the PyMuPDF fallback`);
      const failed = (job.page_results || []).filter((page) => page.engine === "failed").length;
      if (failed) parts.push(`${failed} could not be read`);
      return `${parts.join(", ")}.${time ? ` Took ${time}.` : ""}`;
    }
    return `Read with ${engineLabel(job.engine)}.${time ? ` Took ${time}.` : ""}`;
  }

  function renderRail(jobs) {
    /* The rail re-renders on every poll and on every selection; keep the
       keyboard where the person left it. */
    const focusedId = document.activeElement?.closest?.(".job-link")?.dataset?.id;
    jobsList.replaceChildren();
    railEmpty.hidden = jobs.length > 0;
    for (const job of jobs) {
      const item = document.createElement("li");
      const button = document.createElement("button");
      button.type = "button";
      button.className = `job-link ${job.status}`;
      button.dataset.id = job.id;
      if (job.id === activeId) button.setAttribute("aria-current", "true");

      const name = document.createElement("span");
      name.className = "job-name";
      name.textContent = job.filename;

      const state = document.createElement("span");
      state.className = "job-state";
      state.textContent = stateText(job);

      const date = document.createElement("span");
      date.className = "job-date";
      date.textContent = stamp(job);

      const remove = document.createElement("button");
      remove.type = "button";
      remove.className = "job-delete";
      remove.dataset.id = job.id;
      remove.setAttribute("aria-label", `Delete ${job.filename}`);
      remove.title = "Delete";
      remove.textContent = "\u00d7";
      remove.addEventListener("click", (event) => {
        event.stopPropagation();
        deleteJob(job.id);
      });

      button.append(name, state, date);
      button.addEventListener("click", () => selectJob(job.id));
      item.append(button, remove);
      jobsList.append(item);
    }
    if (focusedId) {
      jobsList.querySelector(`.job-link[data-id="${focusedId}"]`)?.focus({ preventScroll: true });
    }
  }

  async function refreshJobs() {
    let jobs;
    try {
      jobs = await fetchJson("/api/jobs");
    } catch {
      return;
    }
    renderRail(jobs);
    if (jobs.some((job) => job.status === "processing")) {
      schedulePoll();
    }
  }

  function schedulePoll() {
    if (pollTimer) return;
    pollTimer = window.setTimeout(async () => {
      pollTimer = 0;
      await refreshJobs();
      if (activeId) {
        const job = await fetchJson(`/api/jobs/${activeId}`).catch(() => null);
        if (job && job.status !== "processing") {
          await selectJob(activeId, { push: false });
        }
      }
    }, 2000);
  }

  function dots() {
    const holder = document.createElement("span");
    holder.className = "dots";
    holder.setAttribute("aria-hidden", "true");
    holder.append(document.createElement("span"), document.createElement("span"), document.createElement("span"));
    return holder;
  }

  function note(title, body, options = {}) {
    const { reading = false } = options;
    const wrapper = document.createElement("div");
    wrapper.className = "sheet-state";
    if (reading) wrapper.dataset.state = "working";

    const inner = document.createElement("div");
    inner.className = "sheet-state-inner";

    const heading = document.createElement("p");
    heading.className = "sheet-state-title";
    heading.textContent = title;
    if (reading) heading.append(dots());
    inner.append(heading);

    if (body) {
      const text = document.createElement("p");
      text.className = "sheet-state-body";
      text.textContent = body;
      inner.append(text);
    }

    if (reading) {
      const sweep = document.createElement("div");
      sweep.className = "sweep";
      inner.append(sweep);
    }

    wrapper.append(inner);
    docBody.replaceChildren(wrapper);
  }

  function showEmpty() {
    docHead.hidden = true;
    setView("list");
    const wrapper = document.createElement("div");
    wrapper.className = "sheet-empty";
    wrapper.textContent =
      "Nothing open yet. Choose a document on the left, or drop a file anywhere on this page. Press ? for the keys.";
    docBody.replaceChildren(wrapper);
    document.title = "parsr";
  }

  /* Split on the page markers the service emits, keeping each page's number. */
  function pagesOf(markdown) {
    const pages = [];
    const marker = /<!--\s*page\s+(\d+)\s*-->/g;
    let match;
    let start = 0;
    let current = null;
    while ((match = marker.exec(markdown)) !== null) {
      if (current) {
        current.body = markdown.slice(start, match.index);
        pages.push(current);
      }
      current = { page: Number(match[1]), body: "" };
      start = marker.lastIndex;
    }
    if (current) {
      current.body = markdown.slice(start);
      pages.push(current);
    }
    return pages.length ? pages : [{ page: 0, body: markdown }];
  }

  function renderDocument(job, markdown) {
    docHead.hidden = false;
    setView("doc");
    docName.textContent = job.filename;
    docMeta.textContent = metaSentence(job);

    const suggested = job.filename.replace(/\.[^.]+$/, "") || "document";
    downloadLink.href = `/api/jobs/${job.id}/download`;
    downloadLink.setAttribute("download", `${suggested}.md`);

    const engines = new Map((job.page_results || []).map((page) => [page.page, page.engine]));
    const fragment = document.createDocumentFragment();

    for (const part of pagesOf(markdown)) {
      const section = document.createElement("section");
      section.className = "page";

      const rule = document.createElement("div");
      rule.className = "page-rule";

      const folio = document.createElement("div");
      folio.className = "folio";
      if (part.page) {
        const number = document.createElement("span");
        number.textContent = `page ${part.page}`;
        folio.append(number);
        const engine = engines.get(part.page);
        if (engine && engine !== "parse") {
          const label = document.createElement("span");
          label.className = "folio-engine";
          label.textContent = engineLabel(engine);
          folio.append(label);
        }
      }

      const body = document.createElement("div");
      body.className = "page-body";
      body.innerHTML = window.marked ? marked.parse(part.body) : escapeHtml(part.body);

      section.append(rule, folio, body);
      fragment.append(section);
    }

    docBody.replaceChildren(fragment);
    docBody.classList.remove("doc-in");
    void docBody.offsetWidth;
    docBody.classList.add("doc-in");
    document.title = `${job.filename} · parsr`;
  }

  function escapeHtml(text) {
    const holder = document.createElement("pre");
    holder.textContent = text;
    return holder.innerHTML;
  }

  async function selectJob(id, options = {}) {
    const { push = true } = options;
    activeId = id;
    if (push) {
      history.pushState({ job: id }, "", `/job/${id}`);
    }
    await refreshJobs();

    let job;
    try {
      job = await fetchJson(`/api/jobs/${id}`);
    } catch (error) {
      activeJob = null;
      docHead.hidden = true;
      note("That job is gone.", error.message);
      setView("doc");
      return;
    }
    activeJob = job;

    if (job.status === "processing") {
      docHead.hidden = true;
      note("Reading the document.", "The text appears here as soon as extraction finishes.", {
        reading: true,
      });
      setView("doc");
      schedulePoll();
      return;
    }
    if (job.status === "failed") {
      docHead.hidden = true;
      note("This document could not be read.", job.error || "The extractor failed.");
      setView("doc");
      return;
    }

    let content;
    try {
      ({ content } = await fetchJson(`/api/jobs/${id}/content`));
    } catch (error) {
      docHead.hidden = true;
      note("The text is not available.", error.message);
      setView("doc");
      return;
    }
    activeMarkdown = content;
    renderDocument(job, content);
  }

  function legacyCopy(text) {
    const area = document.createElement("textarea");
    area.value = text;
    area.setAttribute("readonly", "");
    area.style.position = "fixed";
    area.style.top = "-1000px";
    document.body.append(area);
    area.select();
    let copied = false;
    try {
      copied = document.execCommand("copy");
    } catch {
      copied = false;
    }
    area.remove();
    return copied;
  }

  async function copyMarkdown() {
    if (!activeMarkdown) return;
    let copied = false;
    try {
      await navigator.clipboard.writeText(activeMarkdown);
      copied = true;
    } catch {
      copied = legacyCopy(activeMarkdown);
    }
    copyButton.textContent = copied ? "Copied" : "Copy failed";
    window.setTimeout(() => {
      copyButton.textContent = "Copy markdown";
    }, 1600);
  }

  async function upload(file, name, options) {
    if (!file) return;
    const form = new FormData();
    form.append("file", file, name || file.name || "pasted");
    if (options) {
      if (options.format) form.append("format", options.format);
      if (options.transcriptMode) form.append("transcript_mode", options.transcriptMode);
    }
    docHead.hidden = true;
    note(`Uploading ${file.name}.`, "Extraction starts as soon as the upload finishes.", {
      reading: true,
    });
    try {
      const { job_id } = await fetchJson("/parse", { method: "POST", body: form });
      await selectJob(job_id);
      focusJob(job_id);
    } catch (error) {
      note("That upload failed.", error.message);
    }
  }

  /* Audio gets its own step: the person picks the output format before the
     file leaves the browser. Everything else uploads straight away. */
  const AUDIO_EXTENSIONS = new Set([
    ".mp3", ".mpga", ".mpeg", ".mp2", ".wav", ".flac", ".ogg", ".oga", ".opus",
    ".m4a", ".m4b", ".aac", ".wma", ".aiff", ".aif",
    /* Containers whose audio track ffmpeg extracts; the server sniffs the
       same EBML/ftyp families, so the panel has to agree with it. */
    ".webm", ".mkv", ".mp4", ".m4v", ".mov",
  ]);

  function isAudioFile(file) {
    if (!file) return false;
    if (file.type && file.type.startsWith("audio/")) return true;
    const match = /\.[^.]+$/.exec(file.name || "");
    return Boolean(match && AUDIO_EXTENSIONS.has(match[0].toLowerCase()));
  }

  function requestAudioOptions(file, name) {
    pendingAudio = { file, name: name || file.name || "pasted" };
    audioName.textContent = pendingAudio.name;
    audioPanel.hidden = false;
    audioPanel.querySelector('input[name="audio-format"][value="text"]').checked = true;
    audioPanel.querySelector('input[name="audio-mode"][value="verbatim"]').checked = true;
    audioPanel.querySelector(".audio-card").focus();
  }

  function closeAudioPanel() {
    audioPanel.hidden = true;
    pendingAudio = null;
  }

  function confirmAudio() {
    if (!pendingAudio) return;
    const { file, name } = pendingAudio;
    const format = audioPanel.querySelector('input[name="audio-format"]:checked')?.value || "text";
    const mode = audioPanel.querySelector('input[name="audio-mode"]:checked')?.value || "verbatim";
    closeAudioPanel();
    upload(file, name, { format, transcriptMode: mode });
  }

  function timestampName(extension) {
    const now = new Date();
    const pad = (value) => String(value).padStart(2, "0");
    const date = `${now.getFullYear()}${pad(now.getMonth() + 1)}${pad(now.getDate())}`;
    const time = `${pad(now.getHours())}${pad(now.getMinutes())}${pad(now.getSeconds())}`;
    return `pasted-${date}-${time}.${extension}`;
  }

  /* A pasted fragment with block structure keeps its structure; a bare
     paragraph or a code snippet is better off as plain markdown. */
  function looksLikeBlocks(markup) {
    return /<(p|div|h[1-6]|li|table|blockquote|section|article)\b/i.test(markup);
  }

  function csvCell(value) {
    return /[",\n]/.test(value) ? `"${value.replace(/"/g, '""')}"` : value;
  }

  /* Rows copied out of a spreadsheet arrive tab-separated. Only treat text as
     tabular when every line is tabular and none of them is indented code. */
  function tabRows(text) {
    const lines = text
      .replace(/\r\n?/g, "\n")
      .split("\n")
      .filter((line) => line.trim() !== "");
    if (lines.length < 2 || lines.some((line) => line.startsWith("\t"))) return null;
    const widths = lines.map((line) => line.split("\t").length);
    if (widths.some((width) => width < 2) || new Set(widths).size !== 1) return null;
    if (widths[0] > 24) return null;
    return lines.map((line) => line.split("\t").map(csvCell).join(",")).join("\n");
  }

  /* The service takes JPEG, so a clipboard image is redrawn onto a white sheet. */
  async function toJpeg(blob) {
    const bitmap = await createImageBitmap(blob);
    const canvas = document.createElement("canvas");
    canvas.width = bitmap.width;
    canvas.height = bitmap.height;
    const context = canvas.getContext("2d");
    context.fillStyle = "#ffffff";
    context.fillRect(0, 0, canvas.width, canvas.height);
    context.drawImage(bitmap, 0, 0);
    const converted = await new Promise((resolve) => canvas.toBlob(resolve, "image/jpeg", 0.92));
    return converted || blob;
  }

  async function handlePaste(event) {
    const target = event.target;
    if (target && (target.tagName === "INPUT" || target.tagName === "TEXTAREA" || target.isContentEditable)) {
      return;
    }
    const data = event.clipboardData;
    if (!data) return;

    const imageItem = [...data.items].find(
      (item) => item.kind === "file" && item.type.startsWith("image/")
    );
    if (imageItem) {
      event.preventDefault();
      const file = imageItem.getAsFile();
      if (!file) return;
      let jpeg = file;
      try {
        jpeg = await toJpeg(file);
      } catch {
        note("That image could not be read.", "Only images the browser can decode can be pasted.");
        return;
      }
      upload(jpeg, timestampName("jpeg"));
      return;
    }

    const markup = data.getData("text/html");
    const text = data.getData("text/plain");
    const rows = text ? tabRows(text) : null;

    let blob;
    let name;
    if (rows) {
      blob = new Blob([rows], { type: "text/csv" });
      name = timestampName("csv");
    } else if (markup && looksLikeBlocks(markup)) {
      blob = new Blob([markup], { type: "text/html" });
      name = timestampName("html");
    } else if (text && text.trim()) {
      blob = new Blob([text], { type: "text/markdown" });
      name = timestampName("md");
    } else {
      return;
    }

    event.preventDefault();
    if (blob.size > PASTE_LIMIT) {
      note("That paste is too large.", "Paste under 1 MB, or save it as a file and drop it in.");
      return;
    }
    upload(blob, name);
  }

  function focusedJobId() {
    return document.activeElement?.closest?.(".job-link")?.dataset?.id || "";
  }

  function jobButtons() {
    return [...jobsList.querySelectorAll(".job-link")];
  }

  function inRail() {
    return rail.contains(document.activeElement) || document.activeElement === rail;
  }

  function focusActiveJob() {
    const buttons = jobButtons();
    if (!buttons.length) {
      rail.focus({ preventScroll: true });
      return;
    }
    const current = buttons.find((button) => button.getAttribute("aria-current") === "true");
    (current || buttons[0]).focus();
  }

  function focusPage() {
    /* The pane is a scroll target, not a control: focus it silently so the page
       reads as unchanged and only the j/k motion tells you where you are. */
    sheet.focus({ preventScroll: true });
  }

  function scrollStep() {
    /* A little over a paragraph, so held-down j/k still feels quick but a
       single press never skips a whole screen of reading. */
    return Math.min(180, Math.max(96, Math.round(sheet.clientHeight * 0.15)));
  }

  function focusJob(jobId) {
    const button = jobsList.querySelector(`.job-link[data-id="${jobId}"]`);
    if (button && !narrow.matches) {
      button.focus();
      return;
    }
    if (narrow.matches && !docHead.hidden) backButton.focus({ preventScroll: true });
  }

  function stepJob(direction) {
    const buttons = jobButtons();
    if (!buttons.length) return;
    const index = buttons.indexOf(document.activeElement);
    const next = buttons[Math.max(0, Math.min(buttons.length - 1, index + direction))];
    if (!next) return;
    next.focus();
    next.click();
  }

  async function deleteJob(jobId) {
    if (!jobId) return;
    const index = jobButtons().findIndex((button) => button.dataset.id === jobId);
    const wasOpen = jobId === activeId;
    try {
      const response = await fetch(`/api/jobs/${encodeURIComponent(jobId)}`, { method: "DELETE" });
      if (!response.ok && response.status !== 404) throw new Error(String(response.status));
    } catch {
      note("That document could not be deleted.", "It may already be gone; refresh the list.");
      return;
    }
    if (wasOpen) {
      activeId = "";
      activeJob = null;
      activeMarkdown = "";
      history.pushState({}, "", "/");
      showEmpty();
    }
    await refreshJobs();
    const next = jobButtons()[Math.min(Math.max(index, 0), jobButtons().length - 1)];
    if (next) next.focus();
    else rail.focus({ preventScroll: true });
  }

  function closeDocument() {
    activeId = "";
    activeJob = null;
    activeMarkdown = "";
    history.pushState({}, "", "/");
    showEmpty();
    refreshJobs();
    focusActiveJob();
  }

  function toggleKeys(show) {
    keysOverlay.hidden = show === undefined ? !keysOverlay.hidden : !show;
    if (keysOverlay.hidden) {
      focusPage();
    } else {
      keysOverlay.querySelector(".keys-card")?.focus?.();
    }
  }

  function downloadMarkdown() {
    if (!activeId) return;
    downloadLink.click();
  }

  function isTyping(element) {
    return Boolean(
      element &&
        (element.tagName === "INPUT" ||
          element.tagName === "TEXTAREA" ||
          element.isContentEditable)
    );
  }

  function onKey(event) {
    if (event.defaultPrevented || isTyping(event.target)) return;
    if (event.metaKey || event.ctrlKey || event.altKey) return;

    if (!audioPanel.hidden) {
      if (event.key === "Escape") {
        event.preventDefault();
        closeAudioPanel();
      }
      return;
    }

    if (!keysOverlay.hidden) {
      if (["Escape", "q", "?"].includes(event.key)) {
        event.preventDefault();
        toggleKeys(false);
      }
      return;
    }

    switch (event.key) {
      case "j":
        event.preventDefault();
        if (inRail()) stepJob(1);
        else sheet.scrollBy({ top: scrollStep(), behavior: "smooth" });
        break;
      case "k":
        event.preventDefault();
        if (inRail()) stepJob(-1);
        else sheet.scrollBy({ top: -scrollStep(), behavior: "smooth" });
        break;
      case "h":
        event.preventDefault();
        focusActiveJob();
        break;
      case "x":
        event.preventDefault();
        deleteJob(focusedJobId() || activeId);
        break;
      case "l":
        event.preventDefault();
        focusPage();
        break;
      case "u":
        event.preventDefault();
        fileInput.click();
        break;
      case "c":
        event.preventDefault();
        copyMarkdown();
        break;
      case "d":
        event.preventDefault();
        downloadMarkdown();
        break;
      case "g":
        event.preventDefault();
        sheet.scrollTo({ top: 0, behavior: "smooth" });
        break;
      case "G":
        event.preventDefault();
        sheet.scrollTo({ top: sheet.scrollHeight, behavior: "smooth" });
        break;
      case "r":
        event.preventDefault();
        refreshJobs();
        if (activeId) selectJob(activeId, { push: false });
        break;
      case "q":
        event.preventDefault();
        closeDocument();
        break;
      case "?":
        event.preventDefault();
        toggleKeys(true);
        break;
      case "Escape":
        focusPage();
        break;
      default:
        break;
    }
  }

  function bindEvents() {
    document.addEventListener("paste", handlePaste);
    document.addEventListener("keydown", onKey);
    dropZone.addEventListener("click", () => fileInput.click());
    backButton.addEventListener("click", closeDocument);
    narrow.addEventListener("change", () => {
      setView(activeId && !docHead.hidden ? "doc" : "list");
    });
    fileInput.addEventListener("change", () => {
      const file = fileInput.files[0];
      fileInput.value = "";
      if (isAudioFile(file)) requestAudioOptions(file);
      else upload(file);
    });
    audioGo.addEventListener("click", confirmAudio);
    audioCancel.addEventListener("click", closeAudioPanel);
    copyButton.addEventListener("click", copyMarkdown);
  deleteButton.addEventListener("click", () => deleteJob(activeId));

    document.addEventListener("dragenter", (event) => {
      event.preventDefault();
      dragDepth += 1;
      rail.classList.add("dragging");
      dropLabel.textContent = "Drop to parse";
    });
    document.addEventListener("dragover", (event) => event.preventDefault());
    document.addEventListener("dragleave", () => {
      dragDepth = Math.max(0, dragDepth - 1);
      if (dragDepth === 0) {
        rail.classList.remove("dragging");
        dropLabel.textContent = DROP_LABEL;
      }
    });
    document.addEventListener("drop", (event) => {
      event.preventDefault();
      dragDepth = 0;
      rail.classList.remove("dragging");
      dropLabel.textContent = DROP_LABEL;
      const file = event.dataTransfer && event.dataTransfer.files[0];
      if (isAudioFile(file)) requestAudioOptions(file);
      else upload(file);
    });

    window.addEventListener("popstate", () => {
      const match = window.location.pathname.match(/^\/job\/([a-f0-9]+)/);
      if (match) {
        selectJob(match[1], { push: false });
        return;
      }
      activeId = "";
      activeJob = null;
      activeMarkdown = "";
      showEmpty();
      refreshJobs();
    });
  }

  async function init() {
    bindEvents();
    setView("list");
    await refreshJobs();
    if (activeId) {
      await selectJob(activeId, { push: false });
    } else {
      showEmpty();
    }
  }

  document.addEventListener("DOMContentLoaded", init);
})();
