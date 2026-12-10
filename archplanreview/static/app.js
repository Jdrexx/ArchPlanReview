const byId = (id) => document.getElementById(id);
const uploadForm = byId("upload-form");
const searchForm = byId("search-form");
const statusEl = byId("upload-status");
const progress = byId("upload-progress");
const docsEl = byId("documents");
const resultsEl = byId("results");
const viewport = byId("sheet-viewport");
const sheet = byId("sheet-image");
const zoom = byId("zoom");
const before = byId("before");
const after = byId("after");
let documents = [];
let citationRequest = 0;
let searchRequest = 0;

async function api(path, options = {}) {
  const response = await fetch(path, options);
  if (!response.ok) {
    const payload = await response.json().catch(() => ({}));
    throw new Error(
      typeof payload.detail === "string"
        ? payload.detail
        : "Request failed (" + response.status + ").",
    );
  }
  return response.json();
}

function add(parent, tag, text, className) {
  const element = document.createElement(tag);
  if (className) element.className = className;
  element.textContent = text;
  parent.append(element);
  return element;
}

function updatePageLimit(select) {
  const selected = documents.find((item) => String(item.id) === select.value);
  const page = byId(select.id + "-page");
  page.max = selected?.page_count ?? "";
  if (selected && Number(page.value) > selected.page_count)
    page.value = selected.page_count;
}

async function loadDocuments() {
  const payload = await api("/api/documents");
  documents = payload.documents;
  docsEl.replaceChildren();
  if (!documents.length) add(docsEl, "li", "No plans indexed yet.");
  for (const doc of documents) {
    const li = add(docsEl, "li", "");
    add(li, "strong", doc.filename);
    add(li, "small", doc.page_count + " page(s)");
  }
  for (const select of [before, after]) {
    const previous = select.value;
    select.replaceChildren(new Option("Choose a document", ""));
    for (const doc of documents)
      select.append(
        new Option(doc.filename + " · " + doc.page_count + " page(s)", doc.id),
      );
    if (documents.some((doc) => String(doc.id) === previous))
      select.value = previous;
    updatePageLimit(select);
  }
}

const delay = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

async function waitForJob(id) {
  while (true) {
    const job = await api("/api/index-jobs/" + id);
    if (job.state === "failed") throw new Error(job.error);
    if (job.state === "succeeded") return job;
    if (job.total) {
      progress.max = job.total;
      progress.value = job.processed;
    }
    statusEl.textContent =
      job.state === "queued"
        ? "Queued for indexing."
        : job.total
          ? "Processed " + job.processed + " of " + job.total + " pages."
          : "Opening plan…";
    await delay(450);
  }
}

uploadForm.addEventListener("submit", async (event) => {
  event.preventDefault();
  const button = uploadForm.querySelector("button");
  const data = new FormData(uploadForm);
  button.disabled = true;
  progress.hidden = false;
  progress.removeAttribute("value");
  statusEl.textContent = "Uploading plan…";
  try {
    const task = await api("/api/index-jobs", { method: "POST", body: data });
    const job = await waitForJob(task.id);
    statusEl.textContent =
      "Indexed " + job.filename + " (" + job.total + " pages).";
    uploadForm.reset();
    await loadDocuments();
  } catch (error) {
    statusEl.textContent = error.message;
  } finally {
    button.disabled = false;
    progress.hidden = true;
  }
});

searchForm.addEventListener("submit", async (event) => {
  event.preventDefault();
  const query = byId("query").value.trim();
  if (!query) return;
  const request = ++searchRequest;
  resultsEl.classList.remove("empty");
  resultsEl.textContent = "Searching…";
  try {
    const payload = await api("/api/search?q=" + encodeURIComponent(query));
    if (request === searchRequest) renderResults(payload.results, query);
  } catch (error) {
    if (request === searchRequest) resultsEl.textContent = error.message;
  }
});

function renderResults(results, query) {
  resultsEl.replaceChildren();
  if (!results.length) {
    resultsEl.classList.add("empty");
    resultsEl.textContent = "No matches found.";
  }
  for (const hit of results) {
    const card = add(resultsEl, "article", "", "hit");
    add(card, "strong", hit.filename + " · page " + hit.page_number);
    const snippet = add(card, "p", "");
    for (const [index, part] of hit.snippet.split(/\[([^\[\]]+)\]/).entries()) {
      if (index % 2) add(snippet, "mark", part);
      else snippet.append(document.createTextNode(part));
    }
    add(card, "button", "Open cited sheet").addEventListener("click", () =>
      openCitation(hit, query),
    );
  }
}

function setZoom() {
  sheet.style.width = zoom.value + "%";
  byId("zoom-value").textContent = zoom.value + "%";
}

function renderPreview(parent, preview, alt, highlight = false) {
  parent.replaceChildren();
  const image = add(parent, "img", "");
  image.alt = alt;
  image.src = preview.image;
  if (!highlight) return image;
  for (const [x0, y0, x1, y1] of preview.regions) {
    const mark = add(parent, "span", "", "citation-box");
    mark.setAttribute("aria-hidden", "true");
    Object.assign(mark.style, {
      left: x0 * 100 + "%",
      top: y0 * 100 + "%",
      width: (x1 - x0) * 100 + "%",
      height: (y1 - y0) * 100 + "%",
    });
  }
  return image;
}

async function openCitation(hit, query) {
  const request = ++citationRequest;
  const viewer = byId("viewer");
  const state = byId("citation-status");
  const path =
    "/api/documents/" + hit.document_id + "/pages/" + hit.page_number;
  viewer.hidden = false;
  viewer.focus();
  byId("sheet-heading").textContent =
    hit.filename + " · page " + hit.page_number;
  byId("page-text").textContent = "";
  sheet.replaceChildren();
  state.textContent = "Opening cited sheet…";
  try {
    const [preview, page] = await Promise.all([
      api(path + "/preview?q=" + encodeURIComponent(query)),
      api(path),
    ]);
    if (request !== citationRequest) return;
    byId("page-text").textContent =
      page.text || "No text extracted for this page.";
    const image = renderPreview(
      sheet,
      preview,
      "Sheet " + hit.page_number + " from " + hit.filename,
      true,
    );
    setZoom();
    await image.decode();
    if (request !== citationRequest) return;
    if (preview.regions.length) {
      const [x0, y0, x1, y1] = preview.regions[0];
      viewport.scrollTo({
        left: (sheet.offsetWidth * (x0 + x1)) / 2 - viewport.clientWidth / 2,
        top: (sheet.offsetHeight * (y0 + y1)) / 2 - viewport.clientHeight / 2,
      });
      state.textContent =
        preview.regions.length +
        (preview.citation_mode === "ocr" ? " OCR" : "") +
        " highlighted match(es).";
    } else {
      viewport.scrollTo(0, 0);
      state.textContent = "No matching coordinates on this sheet.";
    }
  } catch (error) {
    if (request === citationRequest) state.textContent = error.message;
  }
}

zoom.addEventListener("input", setZoom);
for (const select of [before, after])
  select.addEventListener("change", () => updatePageLimit(select));

byId("compare-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const button = event.currentTarget.querySelector("button");
  const state = byId("comparison-status");
  const old = byId("comparison-before");
  const revised = byId("comparison-after");
  const changes = byId("changes");
  const oldPage = byId("before-page").value;
  const newPage = byId("after-page").value;
  const params = new URLSearchParams({
    before: before.value,
    after: after.value,
    before_page: oldPage,
    after_page: newPage,
  });
  state.textContent = "Comparing…";
  button.disabled = true;
  old.hidden = revised.hidden = true;
  changes.replaceChildren();
  try {
    const [result, baseline, next] = await Promise.all([
      api("/api/compare?" + params),
      api(
        "/api/documents/" +
          params.get("before") +
          "/pages/" +
          oldPage +
          "/preview",
      ),
      api(
        "/api/documents/" +
          params.get("after") +
          "/pages/" +
          newPage +
          "/preview",
      ),
    ]);
    renderPreview(old, baseline, "Earlier sheet, page " + oldPage);
    add(old, "figcaption", "Earlier sheet · page " + oldPage);
    renderPreview(revised, next, "Revised sheet, page " + newPage);
    add(revised, "figcaption", "Revised sheet · page " + newPage);
    old.hidden = revised.hidden = false;
    for (const change of result.changes) {
      const prefix = change.kind === "added" ? "Added · " : "Removed · ";
      add(changes, "li", prefix + change.text, change.kind);
    }
    state.textContent =
      (result.changes.length
        ? result.changes.length + " changed text lines."
        : "No extracted text changes.") +
      (result.truncated ? " Showing the first 2,000 lines per sheet." : "");
  } catch (error) {
    state.textContent = error.message;
  } finally {
    button.disabled = false;
  }
});

loadDocuments().catch((error) => add(docsEl, "li", error.message));
