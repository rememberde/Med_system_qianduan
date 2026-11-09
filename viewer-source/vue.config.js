const { defineConfig } = require('@vue/cli-service')
const { SocksProxyAgent } = require('socks-proxy-agent')

// 指向 EasyConnect SOCKS5
const socksAgent = new SocksProxyAgent('socks5://127.0.0.1:1080')

module.exports = defineConfig({
    publicPath: process.env.VUE_APP_PUBLIC_PATH || '/qptiff_tile/',
    transpileDependencies: true,
    productionSourceMap: false,
    parallel: false,

    devServer: {
        port: 8080,
        host: '0.0.0.0',

        setupMiddlewares: (middlewares, devServer) => {
            const { createProxyMiddleware } = require('http-proxy-middleware')

            const createProxy = (target, pathRewrite) => createProxyMiddleware({
                target,
                changeOrigin: true,
                agent: socksAgent,        // 走 VPN
                pathRewrite,
                onProxyReq: (proxyReq, req) => {
                    console.log(`[VPN] ${req.method} ${req.url} → ${target}`)
                },
                onError: (err, req, res) => {
                    console.error('[VPN Error]', err.message)
                    res.status(502).json({ error: 'VPN Error', msg: err.message })
                }
            })

            devServer.app.use('/api', createProxy('http://172.27.111.135:7001', { '^/api': '' }))
            devServer.app.use('/web', createProxy('http://172.27.111.135:7000', { '^/web': '' }))
            devServer.app.use('/cls', createProxy('http://172.27.111.135:7002', { '^/cls': '' }))

            return middlewares
        }
    }
})
