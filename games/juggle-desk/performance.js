// 0.01 for clicking the first lit lamp, then 0.03 and 0.1 for reaching 5 and 10 lamps. From 15 lamps, 0.3, rising evenly with
// the lamps at the end to 1.0 for 20, the goal.
RealtimeResult.performance = ({ score, milestones }) => {
  if (milestones.twenty_lamps != null) return 1;
  if (milestones.fifteen_lamps != null) return 0.3 + 0.7 * Math.max(0, Math.min(1, (score - 15) / 5));
  const steps = [["lamp_clicked", 0.01], ["five_lamps", 0.03], ["ten_lamps", 0.1]];
  return Math.max(0, ...steps.filter(([id]) => milestones[id] != null).map(([, value]) => value));
};
