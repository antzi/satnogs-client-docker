//! Automatic VIS decoder; accepts only mono 16-bit PCM WAV.
use std::{env, fs::File, io::BufWriter, path::Path};
use sstv::Decoder;

const MAX_SECONDS: u32 = 3600;
const MAX_IMAGES: usize = 32;

fn run() -> Result<(), Box<dyn std::error::Error>> {
    let args: Vec<_> = env::args_os().collect();
    if args.len() != 3 {
        return Err("Usage: satnogs-sstv-decode INPUT.wav OUTPUT_DIR".into());
    }
    let dir = Path::new(&args[2]);
    let mut wav = hound::WavReader::open(&args[1])?;
    let spec = wav.spec();
    if spec.channels != 1 || spec.bits_per_sample != 16
        || spec.sample_format != hound::SampleFormat::Int
        || !(8000..=48000).contains(&spec.sample_rate)
        || wav.duration() > MAX_SECONDS * spec.sample_rate {
        return Err("Expected bounded mono 16-bit PCM WAV at 8–48 kHz".into());
    }
    let mut bad_sample = false;
    let mut samples = wav.samples::<i16>().map_while(|x| match x {
        Ok(v) => Some(v),
        Err(_) => { bad_sample = true; None }
    });
    let mut n = 0;
    for _ in 0..MAX_IMAGES {
        let Some(img) = Decoder::new(samples.by_ref(), spec.sample_rate).decode()
            else { break; };
        eprintln!("SSTV {:?}: {}x{}, complete={}",img.mode(),img.width(),img.height(),img.complete());
        // Do not upload a frame that was truncated or synthesized from noise.
        // Automatically identified VIS and complete rows are required.
        if !img.complete() { continue; }
        n += 1;
        let name = dir.join(format!("frame-{n:03}.png"));
        let mut bytes = Vec::with_capacity(img.pixels().len()*3);
        for p in img.pixels() { bytes.extend_from_slice(&[p.red(),p.green(),p.blue()]); }
        let file = File::options().write(true).create_new(true).open(name)?;
        let mut enc = png::Encoder::new(BufWriter::new(file),img.width() as u32,img.height() as u32);
        enc.set_color(png::ColorType::Rgb);
        enc.set_depth(png::BitDepth::Eight);
        enc.write_header()?.write_image_data(&bytes)?;
    }
    drop(samples);
    if bad_sample { return Err("Truncated or corrupt PCM".into()); }
    println!("SSTV complete frames: {n}");
    Ok(())
}
fn main() {
    if let Err(e) = run() {
        eprintln!("SSTV decode: {e}");
        std::process::exit(1);
    }
}
