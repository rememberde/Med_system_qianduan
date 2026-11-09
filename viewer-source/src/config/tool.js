export const toolGroups = [
    {
        name: '绘制',
        tools: [
            { id: 'rect', label: '矩形', group: 'draw', icon: '🟦' },
            { id: 'poly', label: '多边形', group: 'draw', icon: '🔺' }
        ]
    },
    {
        name: '检测',
        tools: [
            { id: 'cell', label: '细胞检测', group: 'detect', icon: '🧫' }
        ]
    },
    {
        name: '滤波',
        tools: [
            { id: 'blur', label: '高斯模糊', group: 'filter', icon: '〰️' }
        ]
    }
]