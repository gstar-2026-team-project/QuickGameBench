// 0.01 for putting the first piece in its place, then by the pieces in the frame at the end: 0.01 for 2 to 4, 0.02 for 5,
// 0.03 for 6, 0.1 for 7 and 0.3 for 8, and 1.0 for all nine. Having had five pieces in place counts as 5.
RealtimeResult.performance = ({ score, milestones }) => {
  const byPieces = [0, 0, 0.01, 0.01, 0.01, 0.02, 0.03, 0.1, 0.3, 1];
  const steps = [["first_correct", 0.01], ["five_correct", 0.02], ["all_nine", 1]];
  return Math.max(byPieces[Math.min(9, Math.max(0, Math.floor(score)))], Math.max(0, ...steps.filter(([id]) => milestones[id] != null).map(([, value]) => value)));
};
