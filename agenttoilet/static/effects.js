// The station is silent until the spectator opts in. No audio files or preferences are stored.
let audio;
let music = [];
const voices = new Set();
const sound = document.getElementById("sound");
sound.hidden = !window.AudioContext;
sound.addEventListener("click", () => {
  if (audio) {
    music = [];
    voices.clear();
    audio.close();
    audio = null;
  } else {
    audio = new AudioContext();
    audio.resume();
    tone(660, 880, .12);
  }
  sound.setAttribute("aria-pressed", String(Boolean(audio)));
});

function tone(from, to, duration, delay = 0, wave = "sine") {
  const oscillator = audio.createOscillator();
  const volume = audio.createGain();
  const start = audio.currentTime + delay;
  oscillator.type = wave;
  oscillator.frequency.setValueAtTime(from, start);
  oscillator.frequency.exponentialRampToValueAtTime(to, start + duration);
  volume.gain.setValueAtTime(.001, start);
  volume.gain.exponentialRampToValueAtTime(.08, start + .015);
  volume.gain.exponentialRampToValueAtTime(.001, start + duration);
  oscillator.connect(volume).connect(audio.destination);
  voices.add(oscillator);
  oscillator.onended = () => voices.delete(oscillator);
  oscillator.start(start);
  oscillator.stop(start + duration);
  return oscillator;
}

function play(kind) {
  if (!audio) return;
  if (kind === "disco") {
    const notes = [147, 294, 220, 349, 196, 392, 262, 330];
    for (let i = 0; i < 40; i++) {
      const note = notes[i % notes.length];
      music.push(tone(note, note, .24, i / 4, "triangle"));
      if (i % 2 === 0) music.push(tone(130, 40, .18, i / 4));
    }
  } else if (kind === "whoopee_cushion") {
    tone(153, 55, .8, 0, "sawtooth");
  } else if (kind === "squeaky_door") {
    tone(570, 1250, .55, 0, "triangle");
    tone(1250, 380, .45, .48, "triangle");
  } else if (kind === "rattle" || kind === "mystery") {
    tone(220, 60, .14);
    tone(240, 60, .14, .18);
  } else if (kind === "announcement" || kind === "countdown") {
    [660, 494, 392].forEach((note, i) => tone(note, note, .55, i * (kind === "countdown" ? 1 : .28)));
  } else {
    tone(330, 780, .25);
  }
}

const confetti = document.getElementById("at-confetti");
for (let i = 0; i < 60; i++) {
  const piece = document.createElementNS("http://www.w3.org/2000/svg", "rect");
  piece.setAttribute("x", (i * 137) % 800);
  piece.setAttribute("width", 6);
  piece.setAttribute("height", 12);
  piece.setAttribute("fill", ["#b83942", "#184d88", "#f2ae22", "#208966"][i % 4]);
  piece.style.animationDelay = ((i * 73) % 1200) + "ms";
  confetti.append(piece);
}

let active = new Set();
let countdown;
const aliases = {automatic_disco: "disco", confetti_flush: "confetti"};
export function renderEffects(stage, effects, providers, t, providerLabel) {
  sound.title = t("sound");
  sound.setAttribute("aria-label", sound.title);
  const kinds = effects.map(({kind}) => aliases[kind] || kind);
  stage.dataset.effects = kinds.join(" ");
  if (!effects.length && active.size) {
    for (const voice of voices) voice.stop();
    music = [];
  } else if (!kinds.includes("disco") && music.length) {
    for (const note of music) note.stop();
    music = [];
  }
  for (const event of effects) {
    if (active.has(event.id)) continue;
    const kind = aliases[event.kind] || event.kind;
    if (kind === "peek") {
      const known = Object.hasOwn(providers, event.provider);
      stage.dataset.visitor = known ? "known" : "unknown";
      const logo = document.getElementById("visitor-logo");
      if (known) logo.setAttribute("href", "/static/logos/" + event.provider + ".svg");
      else logo.removeAttribute("href");
    }
    if (kind === "countdown") {
      let seconds = 3;
      const display = document.getElementById("at-countdown");
      display.textContent = seconds;
      countdown = setInterval(() => {
        display.textContent = --seconds || "…";
        if (!seconds) clearInterval(countdown);
      }, 1000);
    }
    if (kind !== "disco" || !music.length) play(kind);
  }
  active = new Set(effects.map(event => event.id));
  if (!effects.some(event => event.kind === "countdown")) {
    clearInterval(countdown);
    document.getElementById("at-countdown").textContent = "";
  }
  const banner = document.getElementById("surprise");
  const latest = effects.at(-1);
  banner.hidden = !latest;
  const message = latest ? t("fx_" + latest.kind).replace("{provider}", providerLabel(latest.provider)) : "";
  if (banner.textContent !== message) banner.textContent = message;
}
