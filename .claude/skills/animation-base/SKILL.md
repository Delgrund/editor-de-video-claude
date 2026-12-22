---
name: animation-base
description: Create hand-painted character animations using the Claude Animation Base starter kit, p5.js and p5.brush. Use for Clawd cartoons, acted emotions, storyboard-driven short videos and handmade brush animation.
---

# Claude Animation Base

Read [ANIMATION_GUIDE.md](ANIMATION_GUIDE.md) before planning or changing an animation. It contains the original author workflow and API reference.

Use this folder as the starter project. Copy its source and rendering files into a writable project directory before editing. Read [README.md](README.md) for setup and rendering commands. Inspect package.json before installing the project dependencies.

Build the storyboard, implement shots in src/scenes, then use render.mjs to inspect contact sheets and produce the requested output. The character and motion helpers are in src/clawd.js and src/core.js, with timing and transitions in src/timeline.js.

Rendering requires Node.js, Chrome or Chromium, and ffmpeg. Check the current environment for these tools. If a required tool is unavailable, explain the missing dependency and deliver the usable source and available preview with an accurate rendering status.

Original project and license: https://github.com/JohnHeibel/ClaudeAnimationBase and [LICENSE](LICENSE). This SKILL.md is a packaging adaptation for Claude skill import. The project files retain their original content.
