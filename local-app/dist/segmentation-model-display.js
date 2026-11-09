/* Display aliases only; internal identifiers and saved data are untouched. */
(function () {
// Display aliases only. Never use these labels as API model IDs.
function formatSegmentationModelText(value) {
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

    function cleanElement(element) {
        if (element.matches('script,style,textarea')) return;
        for (const attr of ['title', 'aria-label']) {
            const old = element.getAttribute(attr);
            if (old && /vgdonet|细胞分割|分割模型/i.test(old)) {
                const next = formatSegmentationModelText(old);
                if (next !== old) element.setAttribute(attr, next);
            }
        }
        if (element.matches('input[readonly].el-input__inner,input[readonly].el-select__input') && /vgdonet|细胞分割|分割模型/i.test(element.value)) {
            element.value = formatSegmentationModelText(element.value);
        }
    }
    function cleanText(node) {
        if (!node.parentElement || node.parentElement.closest('script,style,textarea,[contenteditable="true"]')) return;
        if (/vgdonet|细胞分割|分割模型/i.test(node.nodeValue)) {
            const next = formatSegmentationModelText(node.nodeValue);
            if (next !== node.nodeValue) node.nodeValue = next;
        }
    }
    function visit(node) {
        if (node.nodeType === Node.TEXT_NODE) { cleanText(node); return; }
        if (node.nodeType !== Node.ELEMENT_NODE || node.matches('script,style,textarea')) return;
        cleanElement(node);
        const walker = document.createTreeWalker(node, NodeFilter.SHOW_TEXT);
        while (walker.nextNode()) cleanText(walker.currentNode);
        node.querySelectorAll('[title],[aria-label],input[readonly]').forEach(cleanElement);
    }
    visit(document.body);
    new MutationObserver((records) => {
        for (const record of records) {
            if (record.type === 'characterData') cleanText(record.target);
            else if (record.type === 'attributes') cleanElement(record.target);
            else record.addedNodes.forEach(visit);
        }
    }).observe(document.body, {childList:true,subtree:true,characterData:true,attributes:true,attributeFilter:['title','aria-label','value']});
})();
