// Scripted spectator frames only. These never call tools or enter the shared stall.
// Each cue records changes to the previous frame, in milliseconds from the start.
const enter = [600, "enter_toilet", { code: "entered", door: "closed", posture: "standing" }];
const undress = { pants: "down" };
const seated = { posture: "seated" };
const running = { phase: "running", unflushed: true };

export const replays = [
  {
    provider: "google", duration: 10000,
    cues: [
      enter,
      [1600, "lock_door", { door: "locked" }],
      [2600, "take_off_pants", undress],
      [3600, "sit_down", seated],
      [4750, "press_red_button", { code: "unlock", door: "open" }],
      [6550, "effect", { code: "peek", provider: "anthropic" }],
    ],
  },
  {
    provider: "openai", duration: 11000,
    cues: [
      enter,
      [1650, "sit_down", seated],
      [3150, "shit", { code: "soiled_pants", level: "major", soiled: true, phase: "running" }],
      [4900, "take_off_pants", { code: "pants_while_seated", level: "warning" }],
      [6700, "flush", { code: "splash", level: "notice" }],
      [8500, "stand_up", { code: "stood_busy", level: "major", posture: "standing" }],
    ],
  },
  {
    provider: "openai", duration: 9600,
    cues: [
      enter,
      [1600, "take_off_pants", undress],
      [2600, "sit_down", seated],
      [3800, "shit", running],
      [3800, "effect", { code: "automatic_disco", provider: "google" }],
      [5800, "press_red_button", { code: "confetti" }],
    ],
  },
];

export function replayFrame(clip, elapsed) {
  const agent = { provider: clip.provider, pants: "up", phase: "idle" };
  const frame = {
    event: { id: "outside", code: "vacant", provider: clip.provider },
    door: "open", wipes_left: 2, spare_rolls: 2, effects: [], history: [],
  };
  for (const [at, action, cue] of clip.cues) {
    if (at > elapsed) break;
    const { code = action, level = "ok", provider = clip.provider, door, unflushed, ...pose } = cue;
    const row = { action, code, level, provider, seconds: Math.floor((at - enter[0]) / 1000) };
    const id = "replay-" + frame.history.length;
    frame.history.push(row);
    if (action !== "effect") frame.event = { ...row, id };
    Object.assign(agent, pose);
    if (door) frame.door = door;
    if (unflushed) frame.unflushed = true;
    if (action === "press_red_button") frame.button_pressed = true;
    if (action === "effect" || action === "press_red_button" || code === "splash") {
      const duration = code === "automatic_disco" ? 10000 : 4000;
      if (elapsed < at + duration) frame.effects.push({ id, kind: code, provider });
    }
  }
  if (agent.posture) frame.agent = agent;
  return frame;
}
