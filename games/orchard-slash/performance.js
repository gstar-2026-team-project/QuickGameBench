// 0.01 for clearing the single-fruit wave, then 0.03, 0.1 and 0.3 for clearing waves 2, 3 and 4, and 1.0 for all five.
RealtimeResult.performance = ({ milestones }) => {
  const steps = [["wave_one", 0.01], ["wave_two", 0.03], ["wave_three", 0.1], ["wave_four", 0.3], ["won", 1]];
  return Math.max(0, ...steps.filter(([id]) => milestones[id] != null).map(([, value]) => value));
};
