//! Read the first icon resource of a detected local process, without running it.
use base64::{engine::general_purpose::STANDARD, Engine};
use std::{
    os::windows::ffi::OsStrExt,
    path::{Component, Path, Prefix},
    ptr::null_mut,
};
use windows_sys::Win32::{
    Graphics::Gdi::*,
    UI::WindowsAndMessaging::{DestroyIcon, DrawIconEx, PrivateExtractIconsW, DI_NORMAL, HICON},
};

// The UI displays 32 logical pixels, including at 200% scaling.
const SIZE: i32 = 64;
const BYTES: usize = (SIZE * SIZE * 4) as usize;

pub(super) fn from_exe(path: &Path) -> Option<String> {
    // Don't ask Windows to load resources from UNC or device paths.
    let Component::Prefix(prefix) = path.components().next()? else {
        return None;
    };
    if !matches!(prefix.kind(), Prefix::Disk(_) | Prefix::VerbatimDisk(_)) || !path.is_absolute() {
        return None;
    }
    let wide: Vec<_> = path.as_os_str().encode_wide().chain([0]).collect();
    let mut icon = null_mut();
    let mut resource = 0;
    let rgba = unsafe {
        if PrivateExtractIconsW(wide.as_ptr(), 0, SIZE, SIZE, &mut icon, &mut resource, 1, 0) != 1
            || icon.is_null()
        {
            return None;
        }
        let pixels = rasterize(icon);
        DestroyIcon(icon);
        pixels?
    };
    let mut png = Vec::new();
    {
        let mut encoder = png::Encoder::new(&mut png, SIZE as u32, SIZE as u32);
        encoder.set_color(png::ColorType::Rgba);
        encoder.set_depth(png::BitDepth::Eight);
        encoder.set_compression(png::Compression::Fast);
        let mut writer = encoder.write_header().ok()?;
        writer.write_image_data(&rgba).ok()?;
        writer.finish().ok()?;
    }
    Some(format!("data:image/png;base64,{}", STANDARD.encode(png)))
}

fn rasterize(icon: HICON) -> Option<Vec<u8>> {
    // Draw onto black and white to recover alpha for modern *and* legacy masked icons.
    let mut info: BITMAPINFO = unsafe { std::mem::zeroed() };
    info.bmiHeader.biSize = size_of::<BITMAPINFOHEADER>() as u32;
    info.bmiHeader.biWidth = SIZE;
    info.bmiHeader.biHeight = -2 * SIZE; // top down, one panel per background
    info.bmiHeader.biPlanes = 1;
    info.bmiHeader.biBitCount = 32;
    info.bmiHeader.biCompression = BI_RGB;
    let mut bits = null_mut();
    unsafe {
        let dc = CreateCompatibleDC(null_mut());
        if dc.is_null() {
            return None;
        }
        let bmp = CreateDIBSection(dc, &info, DIB_RGB_COLORS, &mut bits, null_mut(), 0);
        let mut result = None;
        if !bmp.is_null() {
            let previous = SelectObject(dc, bmp);
            if !previous.is_null() && !bits.is_null() {
                // 32 bpp means both panels have exactly BYTES bytes, without row padding.
                let ptr = bits.cast::<u8>();
                ptr.write_bytes(0, BYTES);
                ptr.add(BYTES).write_bytes(255, BYTES);
                let draw =
                    |y| DrawIconEx(dc, 0, y, icon, SIZE, SIZE, 0, null_mut(), DI_NORMAL) != 0;
                if draw(0) && draw(SIZE) && GdiFlush() != 0 {
                    let data = std::slice::from_raw_parts(ptr, 2 * BYTES);
                    result = composite(&data[..BYTES], &data[BYTES..]);
                }
                SelectObject(dc, previous);
            }
            DeleteObject(bmp);
        }
        DeleteDC(dc);
        result
    }
}

fn composite(black: &[u8], white: &[u8]) -> Option<Vec<u8>> {
    let mut out = Vec::with_capacity(black.len());
    let mut visible = false;
    for (b, w) in black
        .as_chunks::<4>()
        .0
        .iter()
        .zip(white.as_chunks::<4>().0)
    {
        let a = 255 - w[1].saturating_sub(b[1]);
        if a == 0 {
            out.extend_from_slice(&[0; 4]);
            continue;
        }
        visible = true;
        let channel = |v: u8| ((v as u16 * 255 + a as u16 / 2) / a as u16).min(255) as u8;
        out.extend_from_slice(&[channel(b[2]), channel(b[1]), channel(b[0]), a]);
    }
    visible.then_some(out)
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn preserves_transparency_and_rgb_order() {
        assert_eq!(composite(&[0, 0, 0, 0], &[255; 4]), None);
        assert_eq!(
            composite(&[0, 32, 128, 0], &[127, 159, 255, 0]),
            Some(vec![255, 64, 0, 128])
        );
    }
    #[test]
    fn real_windows_executable_produces_a_square_png() {
        let path = Path::new(&std::env::var_os("SystemRoot").unwrap()).join("explorer.exe");
        let url = from_exe(&path).unwrap();
        let bytes = STANDARD
            .decode(url.strip_prefix("data:image/png;base64,").unwrap())
            .unwrap();
        let image = png::Decoder::new(std::io::Cursor::new(bytes))
            .read_info()
            .unwrap();
        assert_eq!(image.info().size(), (64, 64));
        assert!(from_exe(Path::new(r"\\host\share\game.exe")).is_none());
    }
}
