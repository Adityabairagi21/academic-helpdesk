const line = document.getElementById("waiting");
const STAGES = {
  searching: "Searching the documents",
  checking: "Checking what was found",
  writing: "Writing the answer",
  verifying: "Checking the answer against its sources",
};
let failures = 0;

async function poll() {
  try {
    const response = await fetch(line.dataset.url, { headers: { Accept: "application/json" } });
    if (!response.ok) throw new Error(response.status);
    const message = await response.json();
    failures = 0;
    if (!["queued", "running"].includes(message.status)) {
      location.reload();
      return;
    }
    const text = STAGES[message.stage];
    if (text && line.textContent !== text) line.textContent = text;
  } catch {
    failures += 1;
    if (failures === 5) line.textContent = "The connection was lost. Still trying.";
  }
  setTimeout(poll, Math.min(1500 * (failures + 1), 15000));
}

poll();
