<template>
    <div class="common-layout">
        <el-container class="shell">
            <el-header class="header"><slot name="header" /></el-header>
            <el-main class="main">
                <el-splitter class="workspace-splitter">
                    <el-splitter-panel
                        collapsible
                        size="300px"
                        min="5px"
                        collapsed-size="0px"
                    >
                        <div class="aside-left"><slot name="aside-left" /></div>
                    </el-splitter-panel>

                    <el-splitter-panel>
                        <div class="body"><slot name="body" /></div>
                    </el-splitter-panel>

                    <el-splitter-panel
                        collapsible
                        size="300px"
                        min="5px"
                        collapsed-size="0px"
                    >
                        <div class="aside-right">
                            <slot name="aside-right" />
                        </div>
                    </el-splitter-panel>
                </el-splitter>
            </el-main>
            <el-footer class="footer"><slot name="footer" /></el-footer>
        </el-container>
    </div>
</template>

<script>
export default {
    name: 'LayoutView',
    components: {},
};
</script>

<style scoped>
.common-layout {
    height: 100vh;
    overflow: hidden;
    background: var(--viewer-bg);
}

.shell {
    height: 100%;
    overflow: hidden;
}

.header {
    height: 52px;
    flex-shrink: 0;
    line-height: 52px;
    text-align: center;
    padding: 0;
    border-bottom: 1px solid rgba(255, 255, 255, 0.06);
    background: var(--viewer-header);
}

.main {
    flex: 1;
    min-height: 0;
    padding: 10px;
    overflow: hidden;
    background: var(--viewer-bg);
    box-sizing: border-box;
}

.workspace-splitter {
    height: 100%;
}

.aside-left,
.aside-right {
    height: 100%;
    overflow: hidden;
    background: var(--viewer-surface);
    border: 1px solid var(--viewer-border-soft);
    border-radius: var(--viewer-radius);
    box-shadow: var(--viewer-shadow);
    box-sizing: border-box;
}

.body {
    height: 100%;
    min-height: 0;
    min-width: 0;
    overflow: hidden;
    box-sizing: border-box;
    background: transparent;
}

.footer {
    height: 36px;
    flex-shrink: 0;
    display: flex;
    align-items: center;
    justify-content: center;
    color: var(--viewer-text-muted);
    background: var(--viewer-surface-muted);
    border-top: 1px solid var(--viewer-border-soft);
    font-size: 12px;
    letter-spacing: 0.02em;
}
</style>
