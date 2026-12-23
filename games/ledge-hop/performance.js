// 0.01 for crossing the first gap, then 0.03 and 0.1 for passing checkpoints 1 and 2. Past checkpoint 3, 0.3, rising evenly
// with the distance run toward the flag to 1.0 at the flag, the goal.
RealtimeResult.performance = ({ score, milestones }) => {
  if (milestones.flag_reached != null) return 1;
  // Checkpoint 3 stands 4503 px along the 5559 px course on seed 5, the level everyone plays.
  if (milestones.checkpoint_3 != null) return 0.3 + 0.7 * Math.max(0, Math.min(1, (score - 4503) / (5559 - 4503)));
  const steps = [["first_gap_crossed", 0.01], ["checkpoint_1", 0.03], ["checkpoint_2", 0.1]];
  return Math.max(0, ...steps.filter(([id]) => milestones[id] != null).map(([, value]) => value));
};
