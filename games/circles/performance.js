// 0.01 for hitting a note, then 0.03 and 0.1 for 2 and 3 notes. With 4 notes, 0.3, rising to 0.475, 0.65 and 0.825 as the
// last note's drag is started, its ball moved and its end circle shown, when that is the note missed, and 1.0 for all five.
RealtimeResult.performance = ({ score, milestones }) => {
  const notes = Math.min(5, Math.max(0, Math.floor(score)));
  if (notes < 4) return [0, 0.01, 0.03, 0.1][notes];
  if (notes === 5) return 1;
  const done = milestones.fifth_cleared != null ? 0 : ["fifth_pressed", "fifth_dragged", "fifth_end_shown"].filter(id => milestones[id] != null).length;
  return 0.3 + 0.7 * done / 4;
};
