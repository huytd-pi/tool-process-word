import React, { useEffect, useMemo, useRef, useState } from 'react';
import {
  UploadCloud,
  FileText,
  FolderArchive,
  FolderOpen,
  Image as ImageIcon,
  Eye,
  Edit3,
  Copy,
  Check,
  Trash2,
  RefreshCw,
  Sigma,
  FileCode2,
  Folder
} from 'lucide-react';
import type { ExtractedImageItem, WarningItem } from '../types';
import { convertWordToMarkdown, exportMarkdownBundle } from '../services/api';
import {
  countMathEquations,
  renderMarkdownWithKatex,
  triggerBlobDownload
} from '../services/markdownRenderer';

interface WordToMarkdownWorkspaceProps {
  onWarnings: (warnings: WarningItem[]) => void;
  initialFile?: File | null;
  onInitialFileConsumed?: () => void;
}

function formatBytes(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(2)} MB`;
}

function base64ToUint8Array(base64: string): Uint8Array {
  const binary = atob(base64);
  const bytes = new Uint8Array(binary.length);
  for (let i = 0; i < binary.length; i++) {
    bytes[i] = binary.charCodeAt(i);
  }
  return bytes;
}

function sanitizeLocalFolderName(name: string): string {
  const cleaned = name
    .replace(/[\\/*?:"<>|\r\n\t]/g, '')
    .replace(/\s+/g, ' ')
    .trim()
    .replace(/^\.+|\.+$/g, '');
  return cleaned || 'Tai_Lieu_Markdown';
}

export const WordToMarkdownWorkspace: React.FC<WordToMarkdownWorkspaceProps> = ({
  onWarnings,
  initialFile,
  onInitialFileConsumed
}) => {
  const [selectedFile, setSelectedFile] = useState<File | null>(null);
  const [folderName, setFolderName] = useState<string>('');
  const [markdown, setMarkdown] = useState<string>('');
  const [images, setImages] = useState<ExtractedImageItem[]>([]);
  const [isConverting, setIsConverting] = useState<boolean>(false);
  const [isDownloadingZip, setIsDownloadingZip] = useState<boolean>(false);
  const [isSavingFolder, setIsSavingFolder] = useState<boolean>(false);
  const [isDragging, setIsDragging] = useState<boolean>(false);
  const [activeTab, setActiveTab] = useState<'preview' | 'edit' | 'images'>('preview');
  const [copied, setCopied] = useState<boolean>(false);
  const [savedSuccessMsg, setSavedSuccessMsg] = useState<string>('');

  const fileInputRef = useRef<HTMLInputElement>(null);

  const supportsDirectoryPicker =
    typeof window !== 'undefined' && 'showDirectoryPicker' in window;

  const processDocxFile = async (file: File) => {
    const lower = file.name.toLowerCase();
    if (lower.endsWith('.doc')) {
      alert(
        'File .doc định dạng cũ chưa được hỗ trợ trực tiếp. Vui lòng mở bằng Microsoft Word và chọn Save As (.docx).'
      );
      return;
    }
    if (!lower.endsWith('.docx')) {
      alert('Vui lòng chọn file Word có đuôi .docx');
      return;
    }

    setSelectedFile(file);
    setIsConverting(true);
    setSavedSuccessMsg('');

    try {
      const resp = await convertWordToMarkdown(file);
      setFolderName(resp.folder_name);
      setMarkdown(resp.markdown);
      setImages(resp.images || []);
      onWarnings(resp.warnings || []);
      setActiveTab('preview');
    } catch (err: any) {
      alert(`Lỗi chuyển đổi Word sang Markdown: ${err.message}`);
    } finally {
      setIsConverting(false);
    }
  };

  const handleFileChange = (e: React.ChangeEvent<HTMLInputElement>) => {
    if (e.target.files && e.target.files[0]) {
      processDocxFile(e.target.files[0]);
      e.target.value = '';
    }
  };

  useEffect(() => {
    if (initialFile) {
      void processDocxFile(initialFile);
      onInitialFileConsumed?.();
    }
  }, [initialFile]);

  const handleDrop = (e: React.DragEvent) => {
    e.preventDefault();
    setIsDragging(false);
    if (e.dataTransfer.files && e.dataTransfer.files[0]) {
      processDocxFile(e.dataTransfer.files[0]);
    }
  };

  const handleClear = () => {
    setSelectedFile(null);
    setFolderName('');
    setMarkdown('');
    setImages([]);
    setSavedSuccessMsg('');
    onWarnings([]);
  };

  const activeImages = useMemo(() => {
    if (!markdown) return images;
    return images.filter(
      (img) =>
        markdown.includes(img.relative_path) ||
        markdown.includes(encodeURI(img.relative_path))
    );
  }, [images, markdown]);

  const imageDataMap = useMemo(() => {
    const map: Record<string, string> = {};
    for (const img of images) {
      map[img.relative_path] = `data:${img.mime_type};base64,${img.data_base64}`;
    }
    return map;
  }, [images]);

  const renderedHtml = useMemo(() => {
    return renderMarkdownWithKatex(
      markdown,
      '<div class="preview-empty">Chưa có nội dung. Hãy tải lên file Word <strong>.docx</strong> bên trái để chuyển đổi sang Markdown và trích xuất toàn bộ hình ảnh.</div>',
      imageDataMap
    );
  }, [markdown, imageDataMap]);

  const mathCount = useMemo(() => countMathEquations(markdown), [markdown]);

  const effectiveFolderName = sanitizeLocalFolderName(folderName || 'Tai_Lieu_Markdown');

  const handleDownloadZip = async () => {
    if (!markdown.trim()) return;
    setIsDownloadingZip(true);
    setSavedSuccessMsg('');
    try {
      const { blob, filename } = await exportMarkdownBundle(
        effectiveFolderName,
        markdown,
        activeImages
      );
      triggerBlobDownload(blob, filename);
    } catch (err: any) {
      alert(`Lỗi khi tải thư mục ZIP: ${err.message}`);
    } finally {
      setIsDownloadingZip(false);
    }
  };

  const handleSaveToFolder = async () => {
    if (!markdown.trim() || !supportsDirectoryPicker) return;
    setIsSavingFolder(true);
    setSavedSuccessMsg('');
    try {
      const parentHandle = await (window as any).showDirectoryPicker({ mode: 'readwrite' });
      const targetFolderHandle = await parentHandle.getDirectoryHandle(effectiveFolderName, {
        create: true
      });

      // Write <folderName>.md
      const mdHandle = await targetFolderHandle.getFileHandle(`${effectiveFolderName}.md`, {
        create: true
      });
      const mdWritable = await mdHandle.createWritable();
      await mdWritable.write(markdown);
      await mdWritable.close();

      // Write images into subfolder(s)
      for (const img of activeImages) {
        const parts = img.relative_path.split('/').filter(Boolean);
        if (parts.length === 0) continue;
        let currentDir = targetFolderHandle;
        for (let i = 0; i < parts.length - 1; i++) {
          currentDir = await currentDir.getDirectoryHandle(parts[i], { create: true });
        }
        const imgFileHandle = await currentDir.getFileHandle(parts[parts.length - 1], {
          create: true
        });
        const imgWritable = await imgFileHandle.createWritable();
        const bytes = base64ToUint8Array(img.data_base64);
        await imgWritable.write(bytes);
        await imgWritable.close();
      }

      setSavedSuccessMsg(
        `Đã lưu thư mục "${effectiveFolderName}/" (${activeImages.length} ảnh)`
      );
      setTimeout(() => setSavedSuccessMsg(''), 5000);
    } catch (err: any) {
      if (err?.name !== 'AbortError') {
        alert(`Không thể lưu trực tiếp vào thư mục: ${err.message}`);
      }
    } finally {
      setIsSavingFolder(false);
    }
  };

  const handleCopyMarkdown = () => {
    navigator.clipboard.writeText(markdown);
    setCopied(true);
    setTimeout(() => setCopied(false), 2000);
  };

  return (
    <main className="main-workspace">
      {/* Left Pane: Upload .docx & Bundle Structure */}
      <div className="pane-container input-pane">
        <div className="pane-header">
          <div className="pane-title-group">
            <h2 className="pane-title">1. Tải File Word (.docx)</h2>
          </div>

          <div className="w2m-header-actions">
            {selectedFile && (
              <button
                type="button"
                className="btn-tool btn-danger-ghost"
                onClick={handleClear}
                title="Xóa file và kết quả hiện tại"
              >
                <Trash2 size={14} />
                <span>Xóa Hết</span>
              </button>
            )}
          </div>
        </div>

        <div className="w2m-left-body">
          {/* Dropzone */}
          <div
            className={`w2m-dropzone ${isDragging ? 'w2m-dropzone-active' : ''} ${
              isConverting ? 'w2m-dropzone-loading' : ''
            }`}
            onClick={() => !isConverting && fileInputRef.current?.click()}
            onDragOver={(e) => {
              e.preventDefault();
              setIsDragging(true);
            }}
            onDragLeave={() => setIsDragging(false)}
            onDrop={handleDrop}
          >
            <input
              ref={fileInputRef}
              type="file"
              accept=".docx"
              onChange={handleFileChange}
              style={{ display: 'none' }}
            />

            {isConverting ? (
              <>
                <RefreshCw size={36} className="w2m-drop-icon spin" />
                <div className="w2m-drop-title">Đang chuyển đổi file Word...</div>
                <div className="w2m-drop-desc">
                  Đang trích xuất văn bản, bảng biểu, công thức toán &amp; hình ảnh
                </div>
              </>
            ) : (
              <>
                <UploadCloud size={38} className="w2m-drop-icon" />
                <div className="w2m-drop-title">
                  {selectedFile
                    ? 'Kéo thả hoặc bấm để chọn file Word khác'
                    : 'Kéo thả file Word (.docx) vào đây hoặc bấm để chọn'}
                </div>
                <div className="w2m-drop-desc">
                  Hỗ trợ giữ nguyên tiêu đề, bảng biểu, công thức toán ($...$) và tách toàn bộ ảnh nhúng
                </div>
              </>
            )}
          </div>

          {/* Selected file summary & output folder settings */}
          {selectedFile && (
            <div className="w2m-info-card">
              <div className="w2m-info-row">
                <span className="w2m-info-label">File nguồn:</span>
                <span className="w2m-info-value" title={selectedFile.name}>
                  {selectedFile.name} ({formatBytes(selectedFile.size)})
                </span>
              </div>

              <div className="w2m-folder-input-group">
                <label className="w2m-info-label" htmlFor="w2m-folder-name">
                  Tên thư mục &amp; file .md khi tải về:
                </label>
                <input
                  id="w2m-folder-name"
                  type="text"
                  className="setting-input"
                  value={folderName}
                  onChange={(e) => setFolderName(e.target.value)}
                  placeholder="Tai_Lieu_Markdown"
                />
              </div>
            </div>
          )}

          {/* Folder structure preview */}
          {markdown && (
            <div className="w2m-tree-card">
              <div className="w2m-tree-title">
                <Folder size={15} />
                <span>Cấu trúc thư mục sẽ tải xuống</span>
              </div>

              <div className="w2m-tree-list">
                <div className="w2m-tree-item w2m-tree-root">
                  <FolderOpen size={14} />
                  <span>{effectiveFolderName}/</span>
                </div>
                <div className="w2m-tree-item w2m-tree-level-1">
                  <FileText size={14} className="text-sky" />
                  <span>{effectiveFolderName}.md</span>
                </div>
                {activeImages.length > 0 && (
                  <>
                    <div className="w2m-tree-item w2m-tree-level-1">
                      <Folder size={14} className="text-amber" />
                      <span>images/ ({activeImages.length} ảnh)</span>
                    </div>
                    {activeImages.map((img) => (
                      <div key={img.relative_path} className="w2m-tree-item w2m-tree-level-2">
                        <ImageIcon size={13} className="text-emerald" />
                        <span>{img.filename}</span>
                        <span className="w2m-tree-size">{formatBytes(img.size)}</span>
                      </div>
                    ))}
                  </>
                )}
              </div>
            </div>
          )}
        </div>

        <div className="pane-footer">
          <div className="footer-stats">
            <span>
              Ảnh trích xuất: <strong>{activeImages.length}</strong>
            </span>
            <span>
              Công thức: <strong>{mathCount}</strong>
            </span>
          </div>
          {savedSuccessMsg && <span className="w2m-saved-pill">{savedSuccessMsg}</span>}
        </div>
      </div>

      {/* Right Pane: Preview / Edit / Images & Download Folder */}
      <div className="pane-container preview-pane">
        <div className="pane-header">
          <div className="pane-title-group">
            <h2 className="pane-title">2. Kết Quả Markdown &amp; Hình Ảnh</h2>
            {mathCount > 0 && (
              <span className="math-badge" title="Số công thức toán học trong tài liệu">
                <Sigma size={14} />
                <span>{mathCount} công thức</span>
              </span>
            )}
          </div>

          <div className="tab-group">
            <button
              className={`tab-btn ${activeTab === 'preview' ? 'tab-active' : ''}`}
              onClick={() => setActiveTab('preview')}
            >
              <Eye size={14} />
              <span>Xem Trực Quan</span>
            </button>
            <button
              className={`tab-btn ${activeTab === 'edit' ? 'tab-active' : ''}`}
              onClick={() => setActiveTab('edit')}
            >
              <Edit3 size={14} />
              <span>Sửa Markdown</span>
            </button>
            <button
              className={`tab-btn ${activeTab === 'images' ? 'tab-active' : ''}`}
              onClick={() => setActiveTab('images')}
            >
              <ImageIcon size={14} />
              <span>Hình Ảnh ({activeImages.length})</span>
            </button>
          </div>
        </div>

        {/* Toolbar */}
        <div className="pane-toolbar">
          <div className="toolbar-left" style={{ display: 'flex', gap: '8px' }}>
            <button
              className="btn-tool"
              onClick={handleCopyMarkdown}
              disabled={!markdown.trim()}
              title="Sao chép nội dung Markdown"
            >
              {copied ? <Check size={14} className="text-emerald" /> : <Copy size={14} />}
              <span>{copied ? 'Đã Sao Chép!' : 'Sao Chép Markdown'}</span>
            </button>
          </div>

          <div
            className="toolbar-right"
            style={{ display: 'flex', gap: '8px', alignItems: 'center' }}
          >
            {supportsDirectoryPicker && (
              <button
                className="btn-export-latex"
                onClick={handleSaveToFolder}
                disabled={!markdown.trim() || isSavingFolder}
                title="Chọn vị trí trên máy để lưu thành thư mục thật chứa file .md và ảnh"
              >
                {isSavingFolder ? (
                  <>
                    <RefreshCw size={15} className="spin" />
                    <span>Đang Lưu...</span>
                  </>
                ) : (
                  <>
                    <FolderOpen size={15} />
                    <span>Lưu Thành Folder...</span>
                  </>
                )}
              </button>
            )}

            <button
              className="btn-export-primary"
              onClick={handleDownloadZip}
              disabled={!markdown.trim() || isDownloadingZip}
              title="Tải xuống gói .zip chứa thư mục gồm file .md và thư mục images/"
            >
              {isDownloadingZip ? (
                <>
                  <RefreshCw size={16} className="spin" />
                  <span>Đang Đóng Gói...</span>
                </>
              ) : (
                <>
                  <FolderArchive size={18} />
                  <span>Tải Folder Markdown (.zip)</span>
                </>
              )}
            </button>
          </div>
        </div>

        {/* Content Area */}
        <div className="preview-content-area">
          {activeTab === 'preview' && (
            <div
              className="rendered-document-paper"
              dangerouslySetInnerHTML={{ __html: renderedHtml }}
            />
          )}

          {activeTab === 'edit' && (
            <div className="editor-wrapper">
              <textarea
                className="code-textarea"
                placeholder="Nội dung Markdown sau khi chuyển đổi từ Word sẽ xuất hiện tại đây..."
                value={markdown}
                onChange={(e) => setMarkdown(e.target.value)}
              />
            </div>
          )}

          {activeTab === 'images' && (
            <div className="blocks-inspector">
              {activeImages.length === 0 ? (
                <div className="blocks-empty">
                  Không có hình ảnh nào được trích xuất từ tài liệu Word này.
                </div>
              ) : (
                <div className="w2m-images-grid">
                  {activeImages.map((img) => {
                    const isPreviewable = !['image/x-emf', 'image/x-wmf'].includes(
                      img.mime_type
                    );
                    return (
                      <div key={img.relative_path} className="w2m-image-card">
                        <div className="w2m-image-thumb">
                          {isPreviewable ? (
                            <img
                              src={`data:${img.mime_type};base64,${img.data_base64}`}
                              alt={img.filename}
                            />
                          ) : (
                            <div className="w2m-image-nonpreview">
                              <FileCode2 size={28} />
                              <span>{img.mime_type}</span>
                            </div>
                          )}
                        </div>
                        <div className="w2m-image-meta">
                          <div className="w2m-image-name" title={img.relative_path}>
                            {img.relative_path}
                          </div>
                          <div className="w2m-image-size">{formatBytes(img.size)}</div>
                        </div>
                      </div>
                    );
                  })}
                </div>
              )}
            </div>
          )}
        </div>

        <div className="pane-footer">
          <div className="footer-stats">
            <span>
              Từ: <strong>{markdown.trim() ? markdown.trim().split(/\s+/).length : 0}</strong>
            </span>
            <span>
              Ký tự: <strong>{markdown.length.toLocaleString()}</strong>
            </span>
            <span>
              Hình ảnh: <strong>{activeImages.length}</strong>
            </span>
          </div>
        </div>
      </div>
    </main>
  );
};
