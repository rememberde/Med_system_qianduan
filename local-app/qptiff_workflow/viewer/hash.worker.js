importScripts('https://cdn.jsdelivr.net/npm/spark-md5@3.0.2/spark-md5.min.js'); // 加载外部脚本
self.onmessage = async ({ data: { file, chunkSize } }) => {
    const spark = new SparkMD5.ArrayBuffer();
    try {
        for (let i = 0; i < file.size; i += chunkSize) {
            const buf = await file.slice(i, i + chunkSize).arrayBuffer(); // 超大小会自动截断
            spark.append(buf);
        }
    } catch (error) {
        self.postMessage({ error: error.message });
        return;
    }
    self.postMessage(spark.end()); // 最终字符串
};