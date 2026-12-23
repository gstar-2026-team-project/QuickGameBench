// 0.01 for stepping off a tile marked to crack, then 0.02, 0.03, 0.1 and 0.3 for surviving 1, 2, 3 and 4 waves, and 1.0 for
// all five.
RealtimeResult.performance = ({ score, milestones }) => {
  const byWaves = [0, 0.02, 0.03, 0.1, 0.3, 1];
  return Math.max(byWaves[Math.min(5, Math.max(0, Math.floor(score)))], milestones.dodged != null ? 0.01 : 0);
};
