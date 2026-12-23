// 0.01 for eating the first small fish, then 0.03 for the second, 0.1 for outgrowing the striped fish and 0.3 for outgrowing
// the red fish, and 1.0 for catching it, the goal.
RealtimeResult.performance = ({ milestones }) => {
  const steps = [["first_bite", 0.01], ["rush_warning", 0.03], ["first_growth", 0.1], ["second_growth", 0.3], ["grouper", 1]];
  return Math.max(0, ...steps.filter(([id]) => milestones[id] != null).map(([, value]) => value));
};
