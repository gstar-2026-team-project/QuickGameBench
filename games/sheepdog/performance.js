// 0.01 for penning the first sheep, then by the sheep penned: 0.01 for 2 or 3, 0.02 for 4, 0.03 for 5, 0.1 for 6 and 0.3
// for 7, and 1.0 for all eight.
RealtimeResult.performance = ({ score, milestones }) => {
  const bySheep = [0, 0.01, 0.01, 0.01, 0.02, 0.03, 0.1, 0.3, 1];
  const steps = [["first_penned", 0.01], ["four_penned", 0.02], ["all_penned", 1]];
  return Math.max(bySheep[Math.min(8, Math.max(0, Math.floor(score)))], Math.max(0, ...steps.filter(([id]) => milestones[id] != null).map(([, value]) => value)));
};
