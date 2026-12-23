// 0.01 for clearing wave 1, then 0.03, 0.1 and 0.3 for clearing waves 2, 3 and 4, and 1.0 for all five.
RealtimeResult.performance = ({ milestones }) => {
  const steps = [["wave_1", 0.01], ["wave_2", 0.03], ["wave_3", 0.1], ["wave_4", 0.3], ["wave_5", 1]];
  return Math.max(0, ...steps.filter(([id]) => milestones[id] != null).map(([, value]) => value));
};
