// 0.01 for the first bounce, then 0.03, 0.1 and 0.3 for 2, 3 and 4 bounces in a row, and 1.0 for 5, the goal.
RealtimeResult.performance = ({ milestones }) => {
  const steps = [["first_bounce", 0.01], ["two_in_a_row", 0.03], ["three_in_a_row", 0.1], ["four_in_a_row", 0.3], ["five_in_a_row", 1]];
  return Math.max(0, ...steps.filter(([id]) => milestones[id] != null).map(([, value]) => value));
};
