# FAQ

<!--
The home page shows a copy of this FAQ in the FAQ section of index.html.
Whenever this file changes, update index.html in the same commit so the two say the same thing.
-->

### How is this different from other game benchmarks?

Many well-known game benchmarks, such as ARC-AGI-3, are not realtime.

There are realtime game benchmarks.
The closest benchmark today is [Generalist Gaming Agents](https://generalistgaming.org/), which plays each game for 10 minutes.

However, we want to evaluate realtime ability directly.
QuickGameBench focuses on a very short horizon, games of at most a minute, so that superior but slow intelligence cannot save an AI system.
We curate the games so that people clearly outperform AI, by focusing on the parts of play that need adaptive decisions in real time.

We see a space for the smallest possible benchmark: short games of at most a minute each, cheap to run and cheap to train on.

### Why games, and not more economically meaningful tasks?

Our intention is to show that there is a class of tasks that AI cannot perform even though humans can.
Some games do reflect economically meaningful tasks, such as coating a saucepan with butter and driving.
We expect general intelligence to be able to reliably perform these tasks in simulation, before it is able to reliably perform these tasks in real life.

### How is the performance score calibrated?

Currently, each game scores 1 for reaching its goal.

We offer partial credit, but very sparingly.
For example, Summit Rush gives 0.1 for driving a third of its course, and 1.0 only for finishing.

We want to differentiate between agents that are able to make some progress and agents that are not.

The baseline scoring method is to give a pass/fail score.
However, partial credit is useful for rewarding agents that are at least able to make some progress on the task.

People and AI are scored on the same scale.

### How are human participants chosen?

The human participants are acquaintances who had never played the games.
The participants played the games after the final performance score calibrations were done.

### Is AI allowed to write code to solve the game?

Yes, AI is allowed to write code, but the game keeps running while it does.
So an AI system has to choose between acting directly, perhaps inaccurately, and spending tokens on a script that might act more intentionally.
Writing and repairing code while the game runs is one way to build a realtime AI system.

Codex can write and run JavaScript, and on Clear Two GPT-6.2 Sol [wrote a search for where to place each piece](https://hub.harborframework.com/orgs/gstar-2026-team-project/jobs/0e17cd9e-e494-4560-adb7-7bdbb1965a74/trials/8217c974-0848-4581-ada0-6a0a201b1303).
In our runs, Claude Code and the other AI systems can only send keys and clicks.

### Have you optimized the AI systems that play the game?

A little, mostly for speed.
Claude Code and Codex think at low effort and see the screen at a lower resolution, and OpenAI's realtime model runs at minimal effort.
The open models run on our own GPU and write each action without reasoning, with their output held to actions that can be done.
We tried more thinking, but it only makes a model wait longer while the game moves on.
We also tried a slower reasoning model that gives standing orders to a fast decision model, which acts on them, and it did not do better.

There is not much else to optimize, and we do not intend to write a long system prompt.
Each prompt describes the inputs and the outputs, with some general advice on acting in real time, such as “Think briefly, then commit”, and nothing about any particular game.
Every AI system gets the same brief a person does.

### Have you tried training a model to solve your games?

Yes, with reinforcement learning on open models.
On a single game it helps: one model more than doubled its Circles score once we rewarded each step of a drag rather than only the finished note.
Across many games, training lifted the games the model trained on, but on 14 games it had never seen, it did no better than before.

Learning from our scripted solutions made it worse, and so did thinking on every turn.
Holding the output to valid actions and running one game at a time tripled the score before any training.
We do not list a trained model on the leaderboard, since it would be scored on games it trained on.
The [technical report](https://gstar-2026-team-project.github.io/quickgamebench-reports/report/final-paper.pdf) has the details.

### Can the scores be reproduced?

Each AI system is tested on each game three times.
We calculate an error bar on the performance of the agents.

The games are deterministic, but rerunning an AI system usually gives a different score.
Our goal is not to crown the best AI system, but to show that there is a kind of activity in which people clearly outperform AI.

### Are the games designed for humans to outperform AI?

Yes, each game is designed so that people clearly do better than AI, as the [game requirements](games/REQUIREMENTS.md) say.

Humans and AI systems have the same access to the games.

AI should not have access to the underlying code before playing the games.

### Is it unfair that closed-source models are handicapped by latency?

No, because we want to measure the product impact.
Whoever uses a product feels its latency, whatever the cause.
A server round trip takes about 300 milliseconds, and human reaction time is also about this much.
