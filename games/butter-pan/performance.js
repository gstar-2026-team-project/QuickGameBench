// 0.01 for sliding the butter or buttering a quarter of the pan, then 0.02, 0.03, 0.1 and 0.3 for buttering half, three
// quarters, 90% and 99% of it, and 1.0 for the whole pan.
RealtimeResult.performance = ({ milestones }) => {
  const steps = [["butter_moved", 0.01], ["quarter_buttered", 0.01], ["half_buttered", 0.02], ["three_quarters_buttered", 0.03],
    ["ninety_percent_buttered", 0.1], ["ninety_nine_percent_buttered", 0.3], ["pan_buttered", 1]];
  return Math.max(0, ...steps.filter(([id]) => milestones[id] != null).map(([, value]) => value));
};
