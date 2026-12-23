// 0.01 for opening gate 1, then 0.03, 0.1 and 0.3 for opening gates 2, 3 and 4, and 1.0 for all five.
RealtimeResult.performance = ({ milestones }) => {
  const steps = [["gate_1", 0.01], ["gate_2", 0.03], ["gate_3", 0.1], ["gate_4", 0.3], ["gate_5", 1]];
  return Math.max(0, ...steps.filter(([id]) => milestones[id] != null).map(([, value]) => value));
};
