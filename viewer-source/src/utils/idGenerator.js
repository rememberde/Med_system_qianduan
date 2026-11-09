let idCounter = 0
export const nextId = () => ++idCounter
/** 还原已保存标注后，避免后续 nextId 与已有 id 冲突 */
export const ensureMinId = (n) => {
    const num = Number(n)
    if (Number.isFinite(num) && num > idCounter) {
        idCounter = num
    }
}