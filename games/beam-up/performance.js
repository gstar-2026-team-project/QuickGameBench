// 0.01 for beaming up the first sheep, which stands still, then 0.03, 0.1 and 0.3 for 2, 3 and 4 sheep, and 1.0 for all five.
RealtimeResult.performance = ({ score }) => [0, 0.01, 0.03, 0.1, 0.3, 1][Math.min(5, Math.max(0, Math.floor(score)))];
