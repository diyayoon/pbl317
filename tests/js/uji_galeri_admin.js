// Smoke test UI galeri admin (jsdom). Jalankan dari root proyek: npm i jsdom && node tests/js/uji_galeri_admin.js
const { JSDOM } = require('jsdom');
const fs = require('fs');
let html = fs.readFileSync('app/templates/admin/products.html', 'utf8');
html = html.replace(/\{%[\s\S]*?%\}/g, '').replace(/\{\{[\s\S]*?\}\}/g, '0');
const calls = [];
const produk = { id: 7, nama: 'Jam', kategori: 'Jam & Timepiece', era: '1900–1949', asal: 'Swiss', kondisi: 'Good', material: 'Logam',
  autentikasi: 'Verified', harga: 1500000, stok: 2, deskripsi: 'd', gambar: '/media/products/a.jpg', sertifikat_tersedia: true,
  gambar_list: [{ id: 11, url: '/media/products/a.jpg', alt: 'a', utama: true }, { id: 12, url: '/media/products/b.jpg', alt: 'b', utama: false }] };
const dom = new JSDOM(html, { runScripts: 'outside-only', pretendToBeVisual: true, url: 'http://localhost/' });
const w = dom.window;
w.fetch = async (url, opt = {}) => {
  calls.push({ url, method: opt.method || 'GET', body: opt.body });
  const json = (opt.method && opt.method !== 'GET') ? { products: [produk], ok: true } : [produk];
  return { ok: true, status: 200, headers: { get: () => 'application/json' }, json: async () => json, text: async () => JSON.stringify(json) };
};
w.URL.createObjectURL = () => 'blob:x'; w.URL.revokeObjectURL = () => {};
w.eval(fs.readFileSync('app/static/js/admin-products.js', 'utf8'));
const tick = () => new Promise(r => setTimeout(r, 50));
(async () => {
  await tick();
  const d = w.document, ok = (c, m) => { console.log((c ? 'OK   ' : 'GAGAL') + ' ' + m); if (!c) process.exitCode = 1; };
  // buka mode edit lewat tombol edit pada baris tabel
  const editBtn = [...d.querySelectorAll('#adminProductsBody button')].find(b => /edit/i.test(b.textContent));
  ok(!!editBtn, 'tombol Edit ada di tabel'); editBtn.click(); await tick();
  const cards = () => [...d.querySelectorAll('#productGallery .admin-gallery-item')];
  ok(cards().length === 2, 'galeri menampilkan 2 foto lama');
  ok(cards()[0].classList.contains('is-primary'), 'foto pertama berstatus utama');
  const btn = (card, t) => [...card.querySelectorAll('button')].find(b => b.textContent === t);
  btn(cards()[1], 'Jadikan utama').click();
  ok(cards()[1].classList.contains('is-primary'), 'foto lama kedua dijadikan utama');
  btn(cards()[0], 'Hapus').click();
  ok(cards()[0].classList.contains('is-removed'), 'foto pertama ditandai dihapus');
  // tambah 5 foto baru -> hanya 4 diterima (sisa kuota: 1 lama + 4 = 5)
  const input = d.getElementById('productImage');
  const mk = n => new w.File([new Uint8Array([255, 216, 255, 1])], n, { type: 'image/jpeg' });
  Object.defineProperty(input, 'files', { configurable: true, value: [1, 2, 3, 4, 5].map(i => mk(`n${i}.jpg`)) });
  input.dispatchEvent(new w.Event('change')); await tick(); await tick();
  await tick(); await tick();
  ok(cards().length === 2 + 4, 'kuota 5 foto ditegakkan (1 aktif lama + 4 baru + 1 kartu ditandai hapus)');
  // sertifikat
  const cert = d.getElementById('productCertificate');
  Object.defineProperty(cert, 'files', { configurable: true, value: [new w.File(['%PDF-1.4'], 'sert.pdf', { type: 'application/pdf' })] });
  cert.dispatchEvent(new w.Event('change'));
  d.getElementById('adminProductForm').dispatchEvent(new w.Event('submit', { cancelable: true })); await tick(); await tick();
  const put = calls.find(c => c.method === 'PUT');
  ok(!!put, 'PUT terkirim ke /' + (put && put.url));
  const fd = put.body, get = k => fd.getAll(k).map(v => (typeof v === 'string' ? v : v.name));
  ok(JSON.stringify(get('hapus_gambar_ids')) === '["11"]', 'hapus_gambar_ids = [11] -> ' + JSON.stringify(get('hapus_gambar_ids')));
  ok(JSON.stringify(get('foto_utama_id')) === '["12"]', 'foto_utama_id = 12 -> ' + JSON.stringify(get('foto_utama_id')));
  ok(get('gambar').length === 4, '4 file gambar baru dikirim');
  ok(get('sertifikat')[0] === 'sert.pdf', 'sertifikat PDF dikirim');
})();
