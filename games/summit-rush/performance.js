// 0.01 for passing the start gate, then 0.1 for the gate 790 m in. Past the gate 1550 m in, 0.3, rising evenly with the
// distance driven to 1.0 at the finish line, 2340 m in, the goal.
RealtimeResult.performance = ({ score, milestones }) => {
  if (milestones.finish_line != null) return 1;
  if (milestones.second_gate != null) return 0.3 + 0.7 * Math.max(0, Math.min(1, (score - 1550) / (2340 - 1550)));
  const steps = [["start_gate", 0.01], ["first_gate", 0.1]];
  return Math.max(0, ...steps.filter(([id]) => milestones[id] != null).map(([, value]) => value));
};
