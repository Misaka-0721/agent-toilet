const language = document.getElementById("language");
language.addEventListener("change", () => {
  const url = new URL(location.href);
  url.searchParams.set("lang", language.value);
  location.assign(url);
});

const endpoint = document.getElementById("endpoint");
const copyStatus = document.getElementById("copy-status");
async function copyEndpoint() {
  try {
    await navigator.clipboard.writeText(endpoint.value);
    copyStatus.textContent = copyStatus.dataset.success;
  } catch {
    endpoint.select();
    copyStatus.textContent = copyStatus.dataset.failure;
  }
}
document.getElementById("copy").addEventListener("click", copyEndpoint);
document.querySelectorAll("a[data-copy]").forEach(link => link.addEventListener("click", copyEndpoint));
