#!/usr/bin/env python3
"""DiffusionLight-Turbo: chrome balls painted into photos, for learned_light.py.

    python3 -m venv --system-site-packages balls && balls/bin/pip install diffusers transformers accelerate peft safetensors
    balls/bin/python benchmarks/chrome_balls.py captures/learned/*.jpg --out benchmarks/results/light_learned/balls

Written after the paper (Chinchuthakun et al. 2025, arXiv 2507.01305, Secs. V to VII), with the weights of its authors:
Stable Diffusion XL, guided by a depth map, paints a ball of 256 pixels into the middle of a square photo of 1024, in 30
steps of UniPC with guidance 5. The first steps, down to t = 800, use the weights "Turbo", which find the average light, and the
others the weights "Exposure", which make the ball sharp. Every exposure (0, -2.5 and -5 stops) takes a run of
its own from the same noise; what tells them apart is a prompt between "a perfect ..." and "a perfect black dark ... chrome ball".

What the paper leaves open is set as in the example of the depth ControlNet (its scale of 0.5, the depth estimator), and
the mask is 10 pixels larger than the ball on every side. To check all this, --seed 400 paints a ball into a photo of the
paper's web page, which shows the result for this seed.

Writes <photo>_ev0.png, _ev-25.png and _ev-50.png, cut to the ball. Downloads about 11 GB the first time. Takes half a
minute per photo on a GPU, and half an hour on four cores of a CPU that multiplies matrices (AMX). Pictures that are
there already are not painted again.
"""
import argparse
import gc
import time
from pathlib import Path

import numpy as np
import torch
from PIL import Image, ImageDraw

SDXL, CONTROL, VAE, DEPTH = "stabilityai/stable-diffusion-xl-base-1.0", "diffusers/controlnet-depth-sdxl-1.0", "madebyollin/sdxl-vae-fp16-fix", "Intel/dpt-hybrid-midas"
BRIGHT, DARK = "a perfect mirrored reflective chrome ball sphere", "a perfect black dark mirrored reflective chrome ball sphere"
NEGATIVE = "matte, diffuse, flat, dull"
STOPS, LEAST = (0.0, -2.5, -5.0), -5.0
STEPS, GUIDANCE, SWAP, SCALE, CONTROL_SCALE = 30, 5.0, 800, 0.75, 0.5
SIZE, BALL, MARGIN = 1024, 256, 10


def disc(diameter):
    """White in the middle of a black picture."""
    image, a, b = Image.new("L", (SIZE, SIZE)), (SIZE - diameter) / 2, (SIZE + diameter) / 2 - 1
    ImageDraw.Draw(image).ellipse((a, a, b, b), fill=255)
    return image


def square(path):
    """The photo as large as fits, in black."""
    photo, out = Image.open(path).convert("RGB"), Image.new("RGB", (SIZE, SIZE))
    scale = SIZE / max(photo.size)
    w, h = (round(scale * v) for v in photo.size)
    out.paste(photo.resize((w, h), Image.LANCZOS), ((SIZE - w) // 2, (SIZE - h) // 2))
    return out


@torch.no_grad()  # with gradients, the results would keep the text encoders alive
def embed(texts, device, dtype):
    """What the network gets to see of each prompt. The text encoders are not needed again and do not stay in memory."""
    from diffusers import StableDiffusionXLPipeline
    pipe = StableDiffusionXLPipeline.from_pretrained(SDXL, unet=None, vae=None, variant="fp16", torch_dtype=dtype, use_safetensors=True).to(device)
    return [[v for v in pipe.encode_prompt(text, device=device, num_images_per_prompt=1, do_classifier_free_guidance=False) if v is not None] for text in texts]


def load(device, dtype):
    from diffusers import AutoencoderKL, ControlNetModel, StableDiffusionXLControlNetInpaintPipeline, UniPCMultistepScheduler
    parts = dict(torch_dtype=dtype, use_safetensors=True)
    pipe = StableDiffusionXLControlNetInpaintPipeline.from_pretrained(SDXL, controlnet=ControlNetModel.from_pretrained(CONTROL, variant="fp16", **parts), vae=AutoencoderKL.from_pretrained(VAE, **parts),
                                                                     text_encoder=None, text_encoder_2=None, tokenizer=None, tokenizer_2=None, variant="fp16", **parts)
    pipe.scheduler = UniPCMultistepScheduler.from_config(pipe.scheduler.config)
    for name in ("Turbo", "Exposure"):
        pipe.load_lora_weights(f"DiffusionLight/{name}LoRA", adapter_name=name)
    pipe.set_progress_bar_config(disable=True)
    return pipe.to(device)


def depth_with_ball(photos):
    """Depth maps, near is bright, with the ball in front of everything."""
    from transformers import DPTForDepthEstimation, DPTImageProcessor
    model, prepare, out = DPTForDepthEstimation.from_pretrained(DEPTH).eval(), DPTImageProcessor.from_pretrained(DEPTH), []
    ball = disc(BALL)
    for photo in photos:
        with torch.no_grad():
            d = model(**prepare(images=photo, return_tensors="pt")).predicted_depth
        d = torch.nn.functional.interpolate(d[None], size=(SIZE, SIZE), mode="bicubic", align_corners=False)[0, 0].numpy()
        d = Image.fromarray((255 * (d - d.min()) / (d.max() - d.min())).round().astype(np.uint8))
        d.paste(255, mask=ball)
        out.append(d.convert("RGB"))
    return out


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("photos", nargs="+", type=Path)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--turbo-scale", type=float, default=SCALE)
    ap.add_argument("--stops", type=float, nargs="+", default=STOPS)
    ap.add_argument("--whole", action="store_true", help="also the whole picture")
    args = ap.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    device, dtype = ("cuda", torch.float16) if torch.cuda.is_available() else ("cpu", torch.bfloat16)
    path = lambda photo, stop, what="": args.out / f"{photo.stem}_ev{round(10 * stop)}{what}.png"
    todo = [p for p in args.photos if not all(path(p, s).is_file() for s in args.stops)]
    if not todo:
        return
    pictures = [square(p) for p in todo]
    depths, mask = depth_with_ball(pictures), disc(BALL + 2 * MARGIN)
    (bright, bright_all), (dark, dark_all), (without, without_all) = embed((BRIGHT, DARK, NEGATIVE), device, dtype)
    gc.collect()
    pipe = load(device, dtype)
    noise = torch.randn((1, 4, SIZE // 8, SIZE // 8), generator=torch.Generator("cpu").manual_seed(args.seed), dtype=torch.float16)

    def swap(pipe, step, t, values):
        after = pipe.scheduler.timesteps[step + 1:step + 2]
        if t >= SWAP and len(after) and after[0] < SWAP:
            pipe.set_adapters("Exposure", SCALE)
        return values

    for photo, picture, depth in zip(todo, pictures, depths):
        for stop in args.stops:
            if path(photo, stop).is_file():
                continue
            start, k = time.time(), stop / LEAST
            pipe.set_adapters("Turbo", args.turbo_scale)
            image = pipe(prompt_embeds=torch.lerp(bright, dark, k), pooled_prompt_embeds=torch.lerp(bright_all, dark_all, k), negative_prompt_embeds=without, negative_pooled_prompt_embeds=without_all,
                         image=picture, mask_image=mask, control_image=depth, strength=1.0, num_inference_steps=STEPS, guidance_scale=GUIDANCE, controlnet_conditioning_scale=CONTROL_SCALE,
                         height=SIZE, width=SIZE, latents=noise.to(dtype), callback_on_step_end=swap).images[0]
            a = (SIZE - BALL) // 2
            image.crop((a, a, a + BALL, a + BALL)).save(path(photo, stop))
            if args.whole:
                image.save(path(photo, stop, "_whole"))
            print(f"{path(photo, stop).name} after {time.time() - start:.0f} s", flush=True)


if __name__ == "__main__":
    main()
