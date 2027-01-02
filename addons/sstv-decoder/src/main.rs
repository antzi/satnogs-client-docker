//! Automatic VIS decoder; bounded mono PCM from a WAV file or a live pipe.
use std::{env, fs::{self, File}, io::{self, BufReader, BufWriter, Read}, path::Path};
use sstv::Decoder;

const MAX_SECONDS: u32 = 3600;
const MAX_IMAGES: usize = 32;
type Result<T> = std::result::Result<T, Box<dyn std::error::Error>>;

// A buffered blocking iterator is deliberate: the SSTV engine consumes samples
// incrementally and returns immediately after a complete image, not at EOF.
struct PcmInput<R> { reader: R, bad_sample: bool, remaining: u32 }
impl<R: Read> Iterator for PcmInput<R> {
    type Item = i16;
    fn next(&mut self) -> Option<i16> {
        if self.remaining == 0 { return None; }
        let mut b=[0_u8;2];
        match self.reader.read_exact(&mut b[..1]) {
            Ok(()) => {},
            Err(e) if e.kind()==io::ErrorKind::UnexpectedEof => return None,
            Err(_) => { self.bad_sample=true; return None; }
        }
        if self.reader.read_exact(&mut b[1..]).is_err() { self.bad_sample=true; return None; }
        self.remaining -= 1;
        Some(i16::from_le_bytes(b))
    }
}

fn decode_images(samples: &mut impl Iterator<Item=i16>, rate: u32, dir: &Path) -> Result<usize> {
    let mut n = 0;
    for _ in 0..MAX_IMAGES {
        let Some(img) = Decoder::new(samples.by_ref(), rate).decode() else { break; };
        eprintln!("SSTV {:?}: {}x{}, complete={}",img.mode(),img.width(),img.height(),img.complete());
        // Never expose partial/noise-derived frames; VIS and complete rows are required.
        if !img.complete() { continue; }
        n += 1;
        let name=dir.join(format!("frame-{n:03}.png"));
        let temporary=dir.join(format!(".frame-{n:03}.png.partial"));
        let mut bytes=Vec::with_capacity(img.pixels().len()*3);
        for p in img.pixels() { bytes.extend_from_slice(&[p.red(),p.green(),p.blue()]); }
        let file=File::options().write(true).create_new(true).open(&temporary)?;
        let result=(|| -> Result<()> {
            let mut enc=png::Encoder::new(BufWriter::new(file),img.width() as u32,img.height() as u32);
            enc.set_color(png::ColorType::Rgb);
            enc.set_depth(png::BitDepth::Eight);
            let mut writer=enc.write_header()?;
            writer.write_image_data(&bytes)?;
            writer.finish()?;
            // Publish only a closed complete PNG, and never overwrite another image.
            fs::hard_link(&temporary,&name)?;
            Ok(())
        })();
        let _=fs::remove_file(&temporary);
        result?;
    }
    Ok(n)
}

fn run() -> Result<()> {
    let args: Vec<_> = env::args_os().collect();
    let n=if args.len()==4 && args[1]=="--pcm-stdin" {
        let rate:u32=args[2].to_str().ok_or("Invalid PCM rate")?.parse()?;
        if !(8000..=48000).contains(&rate) {return Err("Expected mono s16le PCM at 8–48 kHz".into());}
        let stdin=io::stdin();
        let mut samples=PcmInput{reader:BufReader::new(stdin.lock()),bad_sample:false,remaining:rate*MAX_SECONDS};
        let n=decode_images(&mut samples,rate,Path::new(&args[3]))?;
        if samples.bad_sample {return Err("Truncated or corrupt PCM stream".into());}
        n
    } else if args.len()==3 {
        let mut wav=hound::WavReader::open(&args[1])?;
        let spec=wav.spec();
        if spec.channels!=1 || spec.bits_per_sample!=16 || spec.sample_format!=hound::SampleFormat::Int
            || !(8000..=48000).contains(&spec.sample_rate) || wav.duration()>MAX_SECONDS*spec.sample_rate {
            return Err("Expected bounded mono 16-bit PCM WAV at 8–48 kHz".into());
        }
        let mut bad_sample=false;
        let mut samples=wav.samples::<i16>().map_while(|x|match x {Ok(v)=>Some(v),Err(_)=>{bad_sample=true;None}});
        let n=decode_images(&mut samples,spec.sample_rate,Path::new(&args[2]))?;
        drop(samples);
        if bad_sample {return Err("Truncated or corrupt PCM".into());}
        n
    } else {return Err("Usage: satnogs-sstv-decode INPUT.wav OUTPUT_DIR | --pcm-stdin RATE OUTPUT_DIR".into());};
    println!("SSTV complete frames: {n}");
    Ok(())
}
fn main() {
    if let Err(e)=run() {eprintln!("SSTV decode: {e}"); std::process::exit(1);}
}
