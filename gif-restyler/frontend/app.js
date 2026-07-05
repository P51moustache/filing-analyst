"use strict";

const $ = (id) => document.getElementById(id);

const sections = {
  setup: $("setup"),
  progress: $("progress"),
  result: $("result"),
  failed: $("failed"),
};

let selectedFile = null;
let pollTimer = null;
let currentJobId = null;

function show(name) {
  for (const [key, el] of Object.entries(sections)) el.hidden = key !== name;
}

function setError(message) {
  const el = $("setup-error");
  el.textContent = message;
  el.hidden = !message;
}

function updateGoButton() {
  $("go").disabled = !(selectedFile && $("prompt").value.trim());
}

/* ---------- file selection ---------- */

const dropzone = $("dropzone");
const fileInput = $("file-input");

function acceptFile(file) {
  if (!file) return;
  if (file.type !== "image/gif" && !file.name.toLowerCase().endsWith(".gif")) {
    setError("Please choose a GIF file.");
    return;
  }
  if (file.size > 15 * 1024 * 1024) {
    setError("That file is over the 15 MB limit.");
    return;
  }
  setError("");
  selectedFile = file;
  $("input-preview").src = URL.createObjectURL(file);
  $("file-name").textContent = `${file.name} · ${(file.size / 1024 / 1024).toFixed(2)} MB`;
  $("drop-idle").hidden = true;
  $("drop-selected").hidden = false;
  updateGoButton();
}

dropzone.addEventListener("click", (e) => {
  if (e.target.id !== "clear-file") fileInput.click();
});
dropzone.addEventListener("keydown", (e) => {
  if (e.key === "Enter" || e.key === " ") fileInput.click();
});
fileInput.addEventListener("change", () => acceptFile(fileInput.files[0]));

["dragenter", "dragover"].forEach((evt) =>
  dropzone.addEventListener(evt, (e) => {
    e.preventDefault();
    dropzone.classList.add("dragover");
  })
);
["dragleave", "drop"].forEach((evt) =>
  dropzone.addEventListener(evt, (e) => {
    e.preventDefault();
    dropzone.classList.remove("dragover");
  })
);
dropzone.addEventListener("drop", (e) => acceptFile(e.dataTransfer.files[0]));

$("clear-file").addEventListener("click", () => {
  selectedFile = null;
  fileInput.value = "";
  $("drop-idle").hidden = false;
  $("drop-selected").hidden = true;
  updateGoButton();
});

/* ---------- prompt + presets ---------- */

$("prompt").addEventListener("input", updateGoButton);

$("presets").addEventListener("click", (e) => {
  const btn = e.target.closest("button[data-prompt]");
  if (!btn) return;
  $("prompt").value = btn.dataset.prompt;
  document.querySelectorAll("#presets button").forEach((b) => b.classList.remove("active"));
  btn.classList.add("active");
  updateGoButton();
});

/* ---------- job lifecycle ---------- */

$("go").addEventListener("click", async () => {
  setError("");
  $("go").disabled = true;
  const form = new FormData();
  form.append("gif", selectedFile);
  form.append("prompt", $("prompt").value.trim());

  let job;
  try {
    const res = await fetch("/api/jobs", { method: "POST", body: form });
    const body = await res.json().catch(() => ({}));
    if (!res.ok) throw new Error(body.detail || `Upload failed (${res.status})`);
    job = body;
  } catch (err) {
    setError(err.message);
    updateGoButton();
    return;
  }

  currentJobId = job.id;
  $("progress-original").src = URL.createObjectURL(selectedFile);
  $("progress-preview").removeAttribute("src");
  $("progress-bar").style.width = "0%";
  $("progress-label").textContent = "Queued…";
  show("progress");
  pollTimer = setInterval(poll, 1200);
});

async function poll() {
  let job;
  try {
    const res = await fetch(`/api/jobs/${currentJobId}`);
    if (!res.ok) throw new Error(`Status check failed (${res.status})`);
    job = await res.json();
  } catch {
    return; // transient network blip — keep polling
  }

  if (job.state === "processing" || job.state === "queued") {
    const pct = job.total_frames ? Math.round((100 * job.frames_done) / job.total_frames) : 0;
    $("progress-bar").style.width = `${pct}%`;
    $("progress-label").textContent = job.frames_done
      ? `Frame ${job.frames_done} of ${job.total_frames} (${pct}%)`
      : "Preparing frames…";
    if (job.frames_done > 0) {
      $("progress-preview").src = `/api/jobs/${currentJobId}/preview.png?f=${job.frames_done}`;
    }
  } else if (job.state === "done") {
    clearInterval(pollTimer);
    $("result-original").src = `/api/jobs/${currentJobId}/original.gif`;
    $("result-styled").src = `/api/jobs/${currentJobId}/result.gif`;
    $("download").href = `/api/jobs/${currentJobId}/result.gif`;
    show("result");
  } else if (job.state === "error") {
    clearInterval(pollTimer);
    $("failed-message").textContent = job.error || "Unknown error.";
    show("failed");
  }
}

function reset() {
  clearInterval(pollTimer);
  currentJobId = null;
  updateGoButton();
  show("setup");
}

$("again").addEventListener("click", reset);
$("retry").addEventListener("click", reset);
