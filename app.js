const fileInput = document.getElementById("fileInput");
const dropzone = document.getElementById("dropzone");
const uploadStatus = document.getElementById("uploadStatus");
const workspace = document.getElementById("workspace");
const docName = document.getElementById("docName");
const docStats = document.getElementById("docStats");
const askForm = document.getElementById("askForm");
const questionInput = document.getElementById("questionInput");
const askButton = document.getElementById("askButton");
const messages = document.getElementById("messages");
let currentDocumentId = null;

function setStatus(message, isError = false) {
  uploadStatus.textContent = message;
  uploadStatus.style.color = isError ? "#f19aab" : "#9eabc0";
}

async function upload(file) {
  if (!file) return;
  if (!file.name.toLowerCase().endsWith(".pdf")) return setStatus("Please choose a PDF file.", true);
  const form = new FormData();
  form.append("file", file);
  setStatus("Uploading and reading your document…");
  try {
    const response = await fetch("/api/upload", { method: "POST", body: form });
    const data = await response.json();
    if (!response.ok) throw new Error(data.detail || "Upload failed.");
    currentDocumentId = data.document_id;
    docName.textContent = data.name;
    docStats.textContent = `${data.page_count} pages · ${data.word_count.toLocaleString()} words extracted`;
    workspace.classList.remove("hidden");
    messages.innerHTML = `<div class="welcome-message"><div class="bot-avatar">✦</div><div><strong>Your document is ready.</strong><p>Ask a question to find relevant passages and page references.</p></div></div>`;
    setStatus("Document uploaded successfully.");
    workspace.scrollIntoView({ behavior: "smooth", block: "start" });
  } catch (error) {
    setStatus(error.message, true);
  } finally {
    fileInput.value = "";
  }
}

fileInput.addEventListener("change", event => upload(event.target.files[0]));
["dragenter", "dragover"].forEach(type => dropzone.addEventListener(type, event => {
  event.preventDefault(); dropzone.classList.add("dragover");
}));
["dragleave", "drop"].forEach(type => dropzone.addEventListener(type, event => {
  event.preventDefault(); dropzone.classList.remove("dragover");
}));
dropzone.addEventListener("drop", event => upload(event.dataTransfer.files[0]));

function addMessage(text, type, sources = []) {
  const wrapper = document.createElement("div");
  wrapper.className = `message ${type}`;
  const avatar = document.createElement("div");
  avatar.className = type === "user" ? "bot-avatar" : "bot-avatar";
  avatar.textContent = type === "user" ? "You" : "✦";
  const bubble = document.createElement("div");
  bubble.className = "bubble";
  bubble.textContent = text;
  wrapper.append(avatar, bubble);
  messages.appendChild(wrapper);
  if (sources.length) {
    const sourceRow = document.createElement("div");
    sourceRow.className = "sources";
    sources.forEach(source => {
      const chip = document.createElement("span");
      chip.className = "source-chip";
      chip.textContent = `Page ${source.page}`;
      sourceRow.appendChild(chip);
    });
    messages.appendChild(sourceRow);
  }
  messages.scrollTop = messages.scrollHeight;
}

async function ask(question) {
  if (!currentDocumentId) return setStatus("Upload a PDF first.", true);
  question = question.trim();
  if (!question) return;
  addMessage(question, "user");
  questionInput.value = "";
  askButton.disabled = true;
  askButton.querySelector("span").textContent = "Thinking";
  try {
    const response = await fetch("/api/ask", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ document_id: currentDocumentId, question })
    });
    const data = await response.json();
    if (!response.ok) throw new Error(data.detail || "Could not answer.");
    addMessage(data.answer, "assistant", data.sources || []);
  } catch (error) {
    addMessage(`Sorry, something went wrong: ${error.message}`, "assistant");
  } finally {
    askButton.disabled = false;
    askButton.querySelector("span").textContent = "Ask";
    questionInput.focus();
  }
}

askForm.addEventListener("submit", event => {
  event.preventDefault();
  ask(questionInput.value);
});
document.querySelectorAll(".suggestion").forEach(button => {
  button.addEventListener("click", () => ask(button.textContent));
});
document.getElementById("removeDoc").addEventListener("click", async () => {
  if (currentDocumentId) {
    await fetch(`/api/document/${currentDocumentId}`, { method: "DELETE" }).catch(() => {});
  }
  currentDocumentId = null;
  workspace.classList.add("hidden");
  setStatus("Document removed from this session.");
});