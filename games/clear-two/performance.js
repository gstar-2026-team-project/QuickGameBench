// 0.01 for moving a piece and placing it, then 0.02, 0.03 and 0.1 for a row with 7, 8 and 9 of its 10 cells filled, or a row
// cleared, 0.3 for two rows of 9 at once, and 1.0 for clearing 2 rows with one piece, the goal.
RealtimeResult.performance = ({ score, milestones }) => {
  if (score >= 2) return 1;  // the score is the most rows one piece cleared, so it shows the goal and a row cleared too
  const steps = [["placed_left", 0.01], ["placed_right", 0.01], ["row_of_7", 0.02], ["row_of_8", 0.03], ["row_of_9", 0.1],
    ["row_cleared", 0.1], ["two_rows_of_9", 0.3], ["two_rows_cleared_by_one_piece", 1]];
  return Math.max(score >= 1 ? 0.1 : 0, ...steps.filter(([id]) => milestones[id] != null).map(([, value]) => value));
};
