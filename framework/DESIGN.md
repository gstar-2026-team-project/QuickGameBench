# Design

We are working on intelligently solving realtime games.

We need an interface to standardize how we grade solvers.

Solvers could involve:
- Decision models
- Retrofitted reasoning models
- Post-trained models that are well adapted to the realtime scenario

## Architecture

Game <-> framework <-> solver <-> models, where the interface is between the framework and the solver.

## Inputs and Outputs

Input to your solver:
- Realtime livestream of 768 x 768 frames at 24 FPS
- No score, during the game or after it.
  A human player sees only what the game draws, and a score would be a reward signal a solver could climb that a human does not have.
  The game is graded from the server's recording, after the solver has finished.

Output of your solver:
- Realtime actions, which includes
  - Cursor location
  - Keyboard changes (key-up or key-down)
    - Includes mouse-up and mouse-down
  - (You do not need to produce an action in every frame)

## Reasons for standardization

Reasons why we want a standardized interface:
- We want to allow a large variety of solutions.
  Even if we could post-train a model that is well adapted to the realtime scenario, we want to compare it against solutions involving the best frontier models.
- We want to ensure that solutions only take in image output and produce keyboard actions.
  We do not want to discover that the solution was "hacking" the game by manipulating the game server directly.
- We want to have a standardized gameplay record.

## Frame transport

- Frames are sent uncompressed, as raw RGB pixels, exactly as the game drew them.
  Solvers play over a local Docker network, and humans on a local server or in their own browser, so no game is played over the internet.
- No frame is ever dropped.
- Every frame is sent.
  Which frames a model sees is up to each harness.

## Gameplay records

- A recording keeps every action, the result, and the frames the player saw when acting, as [`RECORDINGS.md`](RECORDINGS.md) has it.
- The games are deterministic, so the seed and the actions regenerate any frame that was not kept.

## Games and hosting

- Games live in this repository, one folder per game: `games/<game>/`, for example `games/clear-two/`.
  Each game's folder is also its page: people play it at `games/<game>/`, through the player.
- Each game can be played in two places:
  - **GitHub Pages:** the game runs in the player's browser, and each frame is drawn as the game drew it.
    Only people can play here, and agents that play in a browser as people do, such as Skydive.
    GitHub Pages is static and cannot send frames to solvers.
  - **Locally:** a server on the player's own machine, or in a Harbor task's Docker network, sends the frames.
    Both humans and solvers can play.
- Games are browser games.
  Each exposes `window.realtimeEnv` with `reset(seed)` and `step(action)`, so the server can step it one frame at a time in headless Chrome.
