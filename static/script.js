const dropArea = document.getElementById("drop-area");
const fileInput = document.getElementById("fileElem");
const selectFilesButton = document.getElementById("select-files-btn");
const processTextButton = document.getElementById("process-text-btn");
const progressBar = document.getElementById("progress-bar");
const status = document.getElementById("status");
const downloads = document.getElementById("downloads");
const errors = document.getElementById("errors");

dropArea.addEventListener("dragover", (event) => {
  event.preventDefault();
  dropArea.classList.add("hover");
});

dropArea.addEventListener("dragleave", () => {
  dropArea.classList.remove("hover");
});

dropArea.addEventListener("drop", (event) => {
  event.preventDefault();
  dropArea.classList.remove("hover");
  upload(event.dataTransfer.files);
});

fileInput.addEventListener("change", () => {
  upload(fileInput.files);
});

selectFilesButton.addEventListener("click", () => {
  fileInput.click();
});

processTextButton.addEventListener("click", () => {
  processTextXML();
});

function switchMode(mode) {
  document.getElementById("upload-mode").style.display =
    mode === "upload" ? "block" : "none";

  document.getElementById("text-mode").style.display =
    mode === "text" ? "block" : "none";

  resetFeedback();
}

window.switchMode = switchMode;

function resetFeedback() {
  progressBar.style.width = "0%";
  status.textContent = "";
  downloads.innerHTML = "";
  errors.innerHTML = "";
}

function renderErrors(items) {
  errors.innerHTML = "";
  items.forEach((item) => {
    const row = document.createElement("p");
    row.className = "error-item";
    row.textContent = `${item.file ? `${item.file}: ` : ""}${item.error}`;
    errors.appendChild(row);
  });
}

function renderDownloads(files) {
  downloads.innerHTML = "";
  files.forEach((file) => {
    const row = document.createElement("a");
    row.href = file.download_url;
    row.textContent = `${file.file} (${file.replacements} icon${file.replacements === 1 ? "" : "s"} fixed)`;
    row.download = "";
    downloads.appendChild(row);
  });
}

function upload(files) {
  resetFeedback();

  if (!files || files.length === 0) {
    status.textContent = "Select at least one XML or Draw.io file.";
    return;
  }

  const formData = new FormData();
  [...files].forEach((file) => formData.append("files", file));

  const xhr = new XMLHttpRequest();
  xhr.open("POST", "/upload");

  xhr.upload.onprogress = (event) => {
    if (event.lengthComputable) {
      progressBar.style.width = `${(event.loaded / event.total) * 100}%`;
      status.textContent = "Uploading and processing files...";
    }
  };

  xhr.onload = () => {
    let payload = {};
    try {
      payload = JSON.parse(xhr.responseText);
    } catch (error) {
      status.textContent = "Unexpected server response.";
      return;
    }

    if (payload.errors?.length) {
      renderErrors(payload.errors);
    }

    if (xhr.status !== 200) {
      status.textContent = payload.error || "No files could be processed.";
      return;
    }

    renderDownloads(payload.files || []);

    if (payload.errors?.length) {
      status.textContent = "Some files were processed successfully.";
    } else {
      status.textContent = "Processing complete.";
    }
  };

  xhr.onerror = () => {
    status.textContent = "Upload failed. Please try again.";
  };

  xhr.send(formData);
}

function processTextXML() {
  resetFeedback();

  const xml = document.getElementById("xmlInput").value;
  if (!xml.trim()) {
    status.textContent = "Paste XML before processing.";
    return;
  }

  status.textContent = "Processing XML...";

  fetch("/process-text", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ xml }),
  })
    .then(async (response) => {
      const data = await response.json();
      if (!response.ok) {
        throw new Error(data.error || "Processing failed.");
      }
      return data;
    })
    .then((data) => {
      const blob = new Blob([data.content], { type: "application/xml" });
      const url = URL.createObjectURL(blob);
      const link = document.createElement("a");
      link.href = url;
      link.download = "fixed.drawio";
      link.click();
      URL.revokeObjectURL(url);

      status.textContent = `Processing complete. ${data.replacements} icon${data.replacements === 1 ? "" : "s"} fixed.`;
    })
    .catch((error) => {
      renderErrors([{ error: error.message }]);
      status.textContent = "Processing failed.";
    });
}
