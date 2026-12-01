const samples = [
  {
    title: 'Bài luyện ngắn · Luyện từ vựng',
    file: '/samples/mau-luyen-tu-vung.csv',
    columns: 'prompt, answer, options',
    note: 'prompt là nghĩa hoặc gợi ý, answer là từ cần nhớ. Cột options để trống. Học viên có thể được hỏi nghĩa sang từ hoặc từ sang nghĩa.',
  },
  {
    title: 'Bài luyện ngắn · Trắc nghiệm ngắn',
    file: '/samples/mau-trac-nghiem-ngan.csv',
    columns: 'prompt, answer, options',
    note: 'options chứa các lựa chọn, cách nhau bởi dấu |. answer phải trùng đúng một lựa chọn.',
  },
  {
    title: 'Kho Luyện tập · nhập từ và nghĩa',
    file: '/samples/mau-kho-luyen-tap.csv',
    columns: 'word, meaning, romaji',
    note: 'word là từ hoặc câu học viên gõ. meaning là nghĩa. romaji có thể để trống. Mỗi dòng thành một mục hình thức Gõ.',
  },
];

export default function CsvFormatGuide() {
  return (
    <details className="rounded-xl border border-slate-200 bg-slate-50 p-4" open>
      <summary className="cursor-pointer text-sm font-semibold text-slate-900">Định dạng tệp CSV</summary>
      <div className="mt-3 space-y-3">
        {samples.map((sample) => (
          <article key={sample.file} className="rounded-lg border border-slate-200 bg-white p-3">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <h4 className="text-sm font-semibold text-slate-900">{sample.title}</h4>
              <a href={sample.file} download className="rounded-lg border border-indigo-200 px-3 py-1.5 text-xs font-semibold text-indigo-800 hover:bg-indigo-50">
                Tải file mẫu
              </a>
            </div>
            <p className="mt-2 font-mono text-xs text-slate-700">{sample.columns}</p>
            <p className="mt-1 text-xs leading-5 text-slate-600">{sample.note}</p>
          </article>
        ))}
        <p className="text-xs text-slate-500">Luyện ký tự không dùng CSV. Giáo viên chọn chữ trên bảng hiragana hoặc katakana. Dòng đầu tiên của tệp phải là tên cột. Tệp lưu ở dạng UTF-8.</p>
      </div>
    </details>
  );
}
