#!/bin/bash
# The performance is the one the first game the solver started published with its result, worked out by the game's own
# performance.js and read from the game server's recordings. verify.py writes it to reward.json, the name Harbor requires.
python /tests/verify.py
