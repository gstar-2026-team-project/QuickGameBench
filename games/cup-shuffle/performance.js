// 0.01 for the first right pick, then 0.03 and 0.1 for ending 1 and 2 right picks ahead of wrong ones, and 1.0 for being 3
// ahead at any point, the goal.
RealtimeResult.performance = ({ score, milestones }) => {
  if (score >= 3 || milestones.three_ahead != null) return 1;
  return Math.max([0, 0.03, 0.1][Math.max(0, Math.floor(score))], milestones.first_correct != null ? 0.01 : 0);
};
