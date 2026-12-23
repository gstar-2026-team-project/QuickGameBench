// 0.01 for sending the first shark away, then 0.1 and 0.3 for a fish still safe when wave 5, the first shark marked 2,
// and wave 9, the first pair, come, and 1.0 for a fish safe until the tide turns, the goal.
RealtimeResult.performance = ({ milestones }) => {
  const steps = [["first_repel", 0.01], ["wave_5", 0.1], ["wave_9", 0.3], ["protected", 1]];
  return Math.max(0, ...steps.filter(([id]) => milestones[id] != null).map(([, value]) => value));
};
