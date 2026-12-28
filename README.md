# StateShift: Evaluating Faithful State Changes in Video World Models

[Blog](https://zunwang1.github.io/blogs/stateshift/) · [Dataset, videos and verdicts](https://huggingface.co/datasets/zunwangunc/StateShift)

![One instruction, two videos. Both end with basil in a red pot, but one of them creates a new pot.](assets/teaser.gif)

StateShift checks whether video models make the change they are asked to make. It has 250 image-to-video tasks: 140 with
a single stage, and 110 with two or three dependent stages in one continuous shot.

Each task gives a first frame and an instruction that says what must change, what state it must reach, and what must
stay the same. A clip is scored on four capabilities:

- **Grounding**: did the model act on the right object?
- **Execution**: did that object reach the intended state?
- **Preservation**: did everything else stay the same?
- **Composition**: did each stage build on the one before? (multi-stage tasks only)

A clip passes only if every answer is yes. If the judge cannot see part of the scene well enough to tell, the clip does
not pass either, even when no capability shows an error.

## Evaluate your model

**1. Get the tasks.**

```bash
git clone https://github.com/wz0919/StateShift && cd StateShift
pip install -r requirements.txt
hf download zunwangunc/StateShift --repo-type dataset --include tasks.jsonl --include "first_frames/*" --local-dir data
```

**2. Generate one clip per task** with your own code. Each line of `data/tasks.jsonl` has a `task_id`, a `first_frame`,
an `instruction` and a suggested length in `target_seconds`. Save the clips as `outputs/my_model/<task_id>.mp4`.

**3. Judge the clips.** This needs `ffprobe` and a Gemini API key, and costs roughly $15 for all 250 clips. Try a few
first with `--limit 3`. An interrupted run continues where it stopped.

```bash
export GEMINI_API_KEY=...
python judge.py --data data --videos outputs/my_model --model my_model
```

**4. Get the scores.**

```bash
python score.py judgments/my_model.jsonl
```

A task without a clip counts as a failure. A model that cannot make long clips can be run on the single-stage tasks only.

## Leaderboard

Percentage of tasks. `python score.py` prints this table from [`results/clips.csv`](results/clips.csv), which has one
row per clip. Settings and versions are in [`results/models.csv`](results/models.csv).

| Model | Pass | Single-stage | Multi-stage | Grounding | Execution | Preservation | Composition |
|---|---:|---:|---:|---:|---:|---:|---:|
| [Kling 4.5 Preview](https://kling.ai/release-note/release-notes/Kling_4_5_Preview) | 72.4 | 81.4 | 60.9 | 96.4 | 82.8 | 90.8 | 92.7 |
| [HappyWan](https://www.alibabacloud.com/blog/from-brief-to-final-cut-happywan-is-now-available_603885) | 69.6 | 77.9 | 59.1 | 94.8 | 78.4 | 91.6 | 92.7 |
| [Seedance 2.5](https://seed.bytedance.com/en/blog/one-take-creation-flexible-referencing-introducing-seedance-2-5) | 43.6 | 50.0 | 35.5 | 84.0 | 60.4 | 81.2 | 83.6 |
| [PAN2-29B](https://arxiv.org/abs/2611.38268) | 36.8 | 49.3 | 20.9 | 82.0 | 45.6 | 72.8 | 66.4 |
| [MiniMax H3 FL2VA](https://huggingface.co/MiniMaxAI/MiniMax-H3) | 31.2 | 35.0 | 26.4 | 81.2 | 48.0 | 60.4 | 69.1 |
| [Gemini Omni 1.2 Flash](https://deepmind.google/models/model-cards/gemini-omni-1-2-flash/) | 29.2 | 40.0 | 15.5 | 80.8 | 50.8 | 55.6 | 60.0 |
| [XGen Jing Flash](https://arxiv.org/abs/2610.19726) | 24.8 | 28.6 | 20.0 | 89.2 | 56.4 | 52.4 | 81.8 |
| [MiniMax H3 Ref2VA](https://huggingface.co/MiniMaxAI/MiniMax-H3) | 16.4 | 21.4 | 10.0 | 79.2 | 36.8 | 50.4 | 59.1 |
| [Cosmos3 Super](https://arxiv.org/abs/2606.02800) | 10.0 | 15.0 | 3.6 | 64.8 | 26.4 | 42.0 | 42.7 |
| [LingBot-Video](https://arxiv.org/abs/2607.07675) | 9.6 | 17.1 | 0.0 | 61.6 | 26.8 | 32.0 | 22.7 |
| [LingBot-World bid](https://arxiv.org/abs/2607.07534) | 8.0 | 11.4 | 3.6 | 53.2 | 19.2 | 44.4 | 21.8 |
| [HunyuanVideo1.5 720p](https://arxiv.org/abs/2511.18870) | 6.4 | 10.0 | 1.8 | 50.8 | 14.4 | 35.2 | 16.4 |
| [LTX-2.5](https://huggingface.co/Lightricks/LTX-2.5) | 6.4 | 8.6 | 3.6 | 51.6 | 16.8 | 32.0 | 30.9 |
| [Cosmos3 Nano](https://arxiv.org/abs/2606.02800) | 4.8 | 7.1 | 1.8 | 48.0 | 16.0 | 27.6 | 25.5 |
| [Hunyuan NoMAS](https://arxiv.org/abs/2610.36729) | 3.2 | 5.7 | 0.0 | 32.8 | 11.6 | 19.2 | 13.6 |
| [Genie 4](https://deepmind.google/models/genie/) | 2.8 | 5.0 | 0.0 | 38.8 | 11.2 | 31.6 | 8.2 |
| [WorldPlay2 fast](https://arxiv.org/abs/2609.35560) | 1.2 | 2.1 | 0.0 | 30.8 | 8.8 | 22.4 | 3.6 |
| [Yume1.5 5B](https://arxiv.org/abs/2512.22096) | 1.2 | 2.1 | 0.0 | 30.8 | 11.6 | 11.6 | 4.5 |
| [Helios](https://arxiv.org/abs/2603.04379) | 1.2 | 1.4 | 0.9 | 16.8 | 5.2 | 8.0 | 3.6 |
| [Evoke](https://arxiv.org/abs/2608.13546) | 0.4 | 0.7 | 0.0 | 34.8 | 11.6 | 16.0 | 1.8 |
| [LingBot-World fast](https://arxiv.org/abs/2607.07534) | 0.0 | 0.0 | 0.0 | 27.2 | 5.6 | 16.4 | 1.8 |
| [WorldPlay2 bi](https://arxiv.org/abs/2609.35560) | – | 12.9 | – | 69.3 | 26.4 | 50.7 | – |
| [Wan2.2 A14B](https://arxiv.org/abs/2503.20314) | – | 8.6 | – | 79.3 | 16.4 | 70.7 | – |
| [LongCat-Video](https://arxiv.org/abs/2510.22200) | – | 7.1 | – | 60.7 | 20.7 | 41.4 | – |
| [Open-Sora 2](https://arxiv.org/abs/2503.09642) | – | 0.7 | – | 37.9 | 16.4 | 25.0 | – |
| [CogVideoX1.5 5B](https://arxiv.org/abs/2408.06072) | – | 0.7 | – | 32.1 | 14.3 | 26.4 | – |
| [HunyuanVideo-I2V](https://arxiv.org/abs/2412.03603) | – | 0.0 | – | 9.3 | 5.0 | 10.0 | – |

PAN2-29B and LingBot-Video were run with their own prompt rewriters. The other models received the instruction in its
original wording. Some of them expect a fixed input format, and there the instruction was placed inside it.

The clips and verdicts behind the table are in the [dataset](https://huggingface.co/datasets/zunwangunc/StateShift), together with
two further tests: six models with a structured prompt, and 30 tasks whose later stages point back to earlier ones instead
of naming the object. Generating or judging again
will not give exactly the same numbers, because hosted models change and sampling varies.

## Files

```text
judge.py         sends a clip, the first frame and the rubric to the judge, and writes the verdict
score.py         turns verdicts into scores
judge_prompt.md  what the judge is told
results/         the scores of every released clip, and the model settings
```

## License

The code is released under the MIT license. See the [dataset card](https://huggingface.co/datasets/zunwangunc/StateShift) for the data.

## Citation

```bibtex
@misc{wang2026stateshift,
  title  = {StateShift: Evaluating Faithful State Changes in Video World Models},
  author = {Wang, Zun and Lin, Han and Cho, Jaemin and Zhang, Yue and Bansal, Mohit},
  year   = {2026},
  note   = {Blog post, URL https://zunwang1.github.io/blogs/stateshift}
}
```
