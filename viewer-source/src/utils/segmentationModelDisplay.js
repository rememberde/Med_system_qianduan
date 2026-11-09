// Display aliases only. Never use these labels as API model IDs.
export function formatSegmentationModelText(value) {
    const stamp = (date, time) =>
        `${date.slice(0, 4)}-${date.slice(4, 6)}-${date.slice(6)} ${time.slice(0, 2)}:${time.slice(2, 4)}:${time.slice(4)}`;
    const text = String(value ?? '')
        .replace(/VGDoNet\s*分割后训练\s+vgdonet-(\d{8})-(\d{6})-([a-z0-9]+)/gi,
            (_, date, time) => `细胞分割后训练 ${stamp(date, time)}`)
        .replace(/base-vgdonet-amodal/gi, '细胞分割基础模型')
        .replace(/vgdonet-(\d{8})-(\d{6})-([a-z0-9]+)/gi,
            (_, date, time) => `分割模型 ${stamp(date, time)}`)
        .replace(/VGDoNet\s*分割后训练/gi, '细胞分割后训练')
        .replace(/VGDoNet\s*细胞分割/gi, '细胞分割')
        .replace(/VGDoNet/gi, '细胞分割模型');
    return /^(?:细胞分割|分割模型)/.test(text.trim())
        ? text.replace(/\s*[（(][^（）()]*[）)]/g, '').trim()
        : text;
}
