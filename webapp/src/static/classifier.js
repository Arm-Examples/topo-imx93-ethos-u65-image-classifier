const $ = (id) => document.getElementById(id);
const button = $("run-button");
const prerequisites = $("prerequisites");
const summary = $("summary");
const imageFile = $("image-file");
const preview = $("preview");
const imageStatus = $("image-status");
const classification = $("classification");
const size = 224;
const inputBytes = 3 * size * size * Float32Array.BYTES_PER_ELEMENT;
let tensorBytes = null;
let prerequisitesOk = false;
let running = false;

function div(className, text) {
  const item = document.createElement("div");
  item.className = className;
  item.textContent = text;
  return item;
}

function renderChecks(container, items) {
  const rows = (items || []).map((check) =>
    div(`check ${check.ok ? "pass" : "fail"}`, `${check.ok ? "PASS" : "FAIL"} ${check.label}`)
  );
  container.replaceChildren(...rows);
}

function updateRunButton() {
  button.disabled =
    running ||
    !prerequisitesOk ||
    !tensorBytes ||
    tensorBytes.byteLength !== inputBytes;
}

function renderPrerequisites(data) {
  prerequisitesOk = Boolean(data?.ok);
  renderChecks(prerequisites, data?.checks);
  updateRunButton();
}

function render(data) {
  summary.textContent = [data.errors?.join("\n"), data.summary].filter(Boolean).join("\n\n");
  renderClassification(data.classification, data.ok);
}

function renderClassification(item, ok = true) {
  classification.replaceChildren();
  if (!ok) {
    classification.appendChild(div("classification-failure", "FAIL"));
  }
  if (!item) {
    if (ok) {
      classification.textContent = "No result";
    }
    return;
  }
  classification.append(...(item.top5 || [item]).map((row, rank) =>
    div(rank ? "class-row" : "class-row top", `${rank + 1}. ${row.label}  class=${row.index}  score=${row.score.toFixed(5)}`)
  ));
}

async function preprocessImage(file) {
  const bitmap = await createImageBitmap(file);
  const ctx = preview.getContext("2d", { willReadFrequently: true });
  const scale = 256 / Math.min(bitmap.width, bitmap.height);
  const cropWidth = size / scale;
  const cropHeight = size / scale;
  const sx = (bitmap.width - cropWidth) / 2;
  const sy = (bitmap.height - cropHeight) / 2;

  ctx.clearRect(0, 0, size, size);
  ctx.drawImage(bitmap, sx, sy, cropWidth, cropHeight, 0, 0, size, size);

  const pixels = ctx.getImageData(0, 0, size, size).data;
  const tensor = new Float32Array(3 * size * size);
  const mean = [0.485, 0.456, 0.406];
  const std = [0.229, 0.224, 0.225];
  const plane = size * size;
  for (let i = 0; i < plane; i += 1) {
    tensor[i] = (pixels[i * 4] / 255 - mean[0]) / std[0];
    tensor[plane + i] = (pixels[i * 4 + 1] / 255 - mean[1]) / std[1];
    tensor[plane * 2 + i] = (pixels[i * 4 + 2] / 255 - mean[2]) / std[2];
  }
  return new Uint8Array(tensor.buffer);
}

async function runInference() {
  if (!prerequisitesOk) {
    classification.textContent = "Board prerequisites failed";
    updateRunButton();
    return;
  }
  if (!tensorBytes || tensorBytes.byteLength !== inputBytes) {
    imageStatus.textContent = "Select an image";
    updateRunButton();
    return;
  }
  running = true;
  updateRunButton();
  classification.textContent = "Running...";
  try {
    const response = await fetch("/api/run-image", {
      method: "POST",
      headers: { "Content-Type": "application/octet-stream" },
      body: tensorBytes,
    });
    const data = await response.json();
    render(data);
  } catch (error) {
    render({ ok: false, errors: [String(error)], summary: "" });
  } finally {
    running = false;
    updateRunButton();
  }
}

async function refreshPrerequisites() {
  try {
    const response = await fetch("/api/prerequisites");
    const data = await response.json();
    renderPrerequisites(data);
  } catch (error) {
    renderPrerequisites({
      ok: false,
      checks: [{ ok: false, label: `Unable to load prerequisites: ${error}` }],
    });
  }
}

imageFile.addEventListener("change", async () => {
  const file = imageFile.files && imageFile.files[0];
  if (!file) {
    tensorBytes = null;
    updateRunButton();
    imageStatus.textContent = "No image";
    return;
  }
  running = true;
  updateRunButton();
  imageStatus.textContent = "Preparing...";
  try {
    tensorBytes = await preprocessImage(file);
    imageStatus.textContent = `${file.name} ready (${size}x${size} NCHW)`;
  } catch (error) {
    tensorBytes = null;
    imageStatus.textContent = String(error);
  } finally {
    running = false;
    updateRunButton();
  }
});

button.addEventListener("click", runInference);
refreshPrerequisites();
