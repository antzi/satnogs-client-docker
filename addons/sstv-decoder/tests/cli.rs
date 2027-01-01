use std::{fs, process::Command};
use sstv::{Encoder,RgbPixel,Synthesizer,modes::{PD_120,ROBOT_36}};

#[test]
fn cli_auto_detects_multiple_modes_and_rejects_noise_and_truncation() {
    let dir=std::env::temp_dir().join(format!("satnogs-sstv-test-{}",std::process::id()));
    fs::create_dir(&dir).unwrap();
    let spec=hound::WavSpec {channels:1,sample_rate:12000,bits_per_sample:16,sample_format:hound::SampleFormat::Int};
    let wav=dir.join("multiple.wav");
    let mut w=hound::WavWriter::create(&wav,spec).unwrap();
    for mode in [ROBOT_36,PD_120] {
        let (width,height)=mode.resolution();
        let pixels=(0..width*height).map(|i| {
            let red=if (i%width)<width/2 {220} else {40};
            RgbPixel::new(red,100,50)
        });
        for sample in Synthesizer::new(Encoder::new(mode,pixels).unwrap(),12000) {
            w.write_sample(sample).unwrap();
        }
        for _ in 0..12000 { w.write_sample(0i16).unwrap(); }
    }
    w.finalize().unwrap();
    let frames=dir.join("frames");fs::create_dir(&frames).unwrap();
    let result=Command::new(env!("CARGO_BIN_EXE_satnogs-sstv-decode")).arg(&wav).arg(&frames).output().unwrap();
    assert!(result.status.success(),"{}",String::from_utf8_lossy(&result.stderr));
    for (name,width,height) in [("frame-001.png",320,240),("frame-002.png",640,496)] {
        let f=fs::File::open(frames.join(name)).unwrap();
        let mut reader=png::Decoder::new(f).read_info().unwrap();
        let mut buf=vec![0;reader.output_buffer_size()];
        let info=reader.next_frame(&mut buf).unwrap();
        assert_eq!((info.width,info.height),(width,height));
        // Left red band and right darker band must survive decoder.
        let left=((height/2*width+width/4)*3) as usize;
        let right=((height/2*width+width*3/4)*3) as usize;
        assert!(buf[left]>buf[right]+90);
    }
    assert_eq!(fs::read_dir(&frames).unwrap().count(),2);
    let no_images=dir.join("negative");fs::create_dir(&no_images).unwrap();
    let noise=dir.join("noise.wav");
    let mut w=hound::WavWriter::create(&noise,spec).unwrap();
    let mut r=42u32;
    for _ in 0..12000*20 {r=r.wrapping_mul(1664525).wrapping_add(1013904223);w.write_sample((r>>16) as i16).unwrap();}
    w.finalize().unwrap();
    let truncated=dir.join("trunc.wav");
    let mut w=hound::WavWriter::create(&truncated,spec).unwrap();
    let pixels=std::iter::repeat_n(RgbPixel::new(200,20,50),320*240);
    for sample in Synthesizer::new(Encoder::new(ROBOT_36,pixels).unwrap(),12000).take(12000*5) {
        w.write_sample(sample).unwrap();
    }
    w.finalize().unwrap();
    for input in [noise,truncated] {
        let result=Command::new(env!("CARGO_BIN_EXE_satnogs-sstv-decode")).arg(input).arg(&no_images).output().unwrap();
        assert!(result.status.success(),"{}",String::from_utf8_lossy(&result.stderr));
        assert_eq!(fs::read_dir(&no_images).unwrap().count(),0);
    }
    fs::remove_dir_all(dir).unwrap();
}
