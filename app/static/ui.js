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
  const downloadLink = document.getElementById("download");
  const fileInput = document.getElementById("file");
  const browseButton = document.getElementById("browse");

  let activeId = sheet.dataset.initialJob || "";
  let activeJob = null;
  let activeMarkdown = "";
  let pollTimer = 0;
  let dragDepth = 0;

  if (window.marked) {
    const renderer = new marked.Renderer();
    /* Parse can emit raw HTML; the sheet renders markdown only. */
    renderer.html = () => "";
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
    jobsList.replaceChildren();
    railEmpty.hidden = jobs.length > 0;
    for (const job of jobs) {
      const item = document.createElement("li");
      const button = document.createElement("button");
      button.type = "button";
      button.className = `job-link ${job.status}`;
      if (job.id === activeId) button.setAttribute("aria-current", "true");

      const name = document.createElement("span");
      name.className = "job-name";
      name.textContent = job.filename;

      const state = document.createElement("span");
      state.className = "job-state";
      state.textContent = stateText(job);

      button.append(name, state);
      button.addEventListener("click", () => selectJob(job.id));
      item.append(button);
      jobsList.append(item);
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

  function note(title, body) {
    const wrapper = document.createElement("div");
    wrapper.className = "sheet-note";
    const heading = document.createElement("strong");
    heading.textContent = title;
    wrapper.append(heading);
    if (body) {
      const text = document.createElement("span");
      text.textContent = body;
      wrapper.append(text);
    }
    docBody.replaceChildren(wrapper);
  }

  function showEmpty() {
    docHead.hidden = true;
    const wrapper = document.createElement("div");
    wrapper.className = "sheet-empty";
    wrapper.textContent =
      "Nothing open yet. Choose a document on the left, or drop a file anywhere on this page.";
    docBody.replaceChildren(wrapper);
    document.title = "parse";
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
    document.title = `${job.filename} · parse`;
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
      return;
    }
    activeJob = job;

    if (job.status === "processing") {
      docHead.hidden = true;
      note("Reading the document.", "The text appears here as soon as extraction finishes.");
      schedulePoll();
      return;
    }
    if (job.status === "failed") {
      docHead.hidden = true;
      note("This document could not be read.", job.error || "The extractor failed.");
      return;
    }

    let content;
    try {
      ({ content } = await fetchJson(`/api/jobs/${id}/content`));
    } catch (error) {
      docHead.hidden = true;
      note("The text is not available.", error.message);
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

  async function upload(file) {
    if (!file) return;
    const form = new FormData();
    form.append("file", file);
    docHead.hidden = true;
    note(`Uploading ${file.name}.`, "Extraction starts as soon as the upload finishes.");
    try {
      const { job_id } = await fetchJson("/parse", { method: "POST", body: form });
      await selectJob(job_id);
    } catch (error) {
      note("That upload failed.", error.message);
    }
  }

  function bindEvents() {
    browseButton.addEventListener("click", () => fileInput.click());
    fileInput.addEventListener("change", () => {
      upload(fileInput.files[0]);
      fileInput.value = "";
    });
    copyButton.addEventListener("click", copyMarkdown);

    document.addEventListener("dragenter", (event) => {
      event.preventDefault();
      dragDepth += 1;
      rail.classList.add("dragging");
    });
    document.addEventListener("dragover", (event) => event.preventDefault());
    document.addEventListener("dragleave", () => {
      dragDepth = Math.max(0, dragDepth - 1);
      if (dragDepth === 0) rail.classList.remove("dragging");
    });
    document.addEventListener("drop", (event) => {
      event.preventDefault();
      dragDepth = 0;
      rail.classList.remove("dragging");
      upload(event.dataTransfer && event.dataTransfer.files[0]);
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
    await refreshJobs();
    if (activeId) {
      await selectJob(activeId, { push: false });
    } else {
      showEmpty();
    }
  }

  document.addEventListener("DOMContentLoaded", init);
})();
