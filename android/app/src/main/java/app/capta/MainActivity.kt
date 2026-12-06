package app.capta

import android.Manifest
import android.content.ClipboardManager
import android.content.Intent
import android.graphics.Bitmap
import android.graphics.BitmapFactory
import android.net.Uri
import android.os.Build
import android.os.Bundle
import android.util.LruCache
import android.widget.Toast
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.activity.enableEdgeToEdge
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.Image
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.*
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.asImageBitmap
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import com.yausername.youtubedl_android.YoutubeDL
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import java.net.URL

private val Accent = Color(0xFFFF7A45)
private val Accent2 = Color(0xFFE0245E)
private val Bg = Color(0xFF0F1014)
private val Panel = Color(0xFF16171D)
private val CardC = Color(0xFF1C1D25)
private val Muted = Color(0xFF8B8E9C)

private val CaptaColors = darkColorScheme(
    primary = Accent, onPrimary = Color.White, secondary = Accent2,
    background = Bg, surface = Panel, surfaceVariant = CardC, onSurface = Color(0xFFECEDF2),
    onSurfaceVariant = Muted, surfaceContainer = Panel, surfaceContainerHigh = CardC,
)

class MainActivity : ComponentActivity() {
    private val shared = MutableStateFlow<String?>(null)

    private val askNotif = registerForActivityResult(ActivityResultContracts.RequestPermission()) {}
    private val askStorage = registerForActivityResult(ActivityResultContracts.RequestPermission()) {}

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        enableEdgeToEdge()
        handleShare(intent)
        if (Build.VERSION.SDK_INT >= 33) askNotif.launch(Manifest.permission.POST_NOTIFICATIONS)
        if (Build.VERSION.SDK_INT < 29) askStorage.launch(Manifest.permission.WRITE_EXTERNAL_STORAGE)
        // downloads que ficaram pela metade (app fechado, celular desligado) continuam sozinhos
        if (Jobs.hasPending()) DownloadService.start(this)
        getSystemService(android.app.NotificationManager::class.java).cancel(BootReceiver.NOTIF_ID)
        setContent { MaterialTheme(colorScheme = CaptaColors) { App(shared) } }
    }

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        handleShare(intent)
    }

    private fun handleShare(i: Intent?) {
        if (i?.action == Intent.ACTION_SEND) {
            val text = i.getStringExtra(Intent.EXTRA_TEXT) ?: return
            shared.value = Regex("https?://\\S+").find(text)?.value ?: text
        }
    }
}

@OptIn(ExperimentalMaterial3Api::class)
@Composable
private fun App(shared: MutableStateFlow<String?>) {
    var tab by rememberSaveable { mutableIntStateOf(0) }
    val terms by Prefs.termsAccepted.collectAsStateWithLifecycle()
    val sharedUrl by shared.collectAsStateWithLifecycle()
    LaunchedEffect(sharedUrl) { if (sharedUrl != null) tab = 0 }

    Scaffold(
        containerColor = Bg,
        topBar = {
            TopAppBar(
                title = {
                    Row(verticalAlignment = Alignment.CenterVertically) {
                        Box(
                            Modifier.size(30.dp).clip(RoundedCornerShape(9.dp))
                                .background(Brush.linearGradient(listOf(Accent, Accent2))),
                            contentAlignment = Alignment.Center
                        ) { Text("↓", color = Color.White, fontWeight = FontWeight.Bold) }
                        Spacer(Modifier.width(10.dp))
                        Text("Capta", fontWeight = FontWeight.SemiBold)
                    }
                },
                colors = TopAppBarDefaults.topAppBarColors(containerColor = Bg)
            )
        },
        bottomBar = {
            NavigationBar(containerColor = Panel) {
                NavigationBarItem(tab == 0, { tab = 0 }, { Icon(Icons.Filled.Add, null) }, label = { Text("Baixar") })
                NavigationBarItem(tab == 1, { tab = 1 }, { Icon(Icons.Filled.List, null) }, label = { Text("Downloads") })
                NavigationBarItem(tab == 2, { tab = 2 }, { Icon(Icons.Filled.Settings, null) }, label = { Text("Ajustes") })
            }
        }
    ) { pad ->
        Box(Modifier.padding(pad).fillMaxSize()) {
            when (tab) {
                0 -> DownloadScreen(sharedUrl, onShared = { shared.value = null }, onQueued = { tab = 1 })
                1 -> JobsScreen()
                else -> SettingsScreen()
            }
        }
    }
    if (!terms) TermsDialog() else UpdatePrompt()
}

/* ---------------- Baixar ---------------- */

@Composable
private fun DownloadScreen(sharedUrl: String?, onShared: () -> Unit, onQueued: () -> Unit) {
    val ctx = LocalContext.current
    val scope = rememberCoroutineScope()
    var url by rememberSaveable { mutableStateOf("") }
    var info by remember { mutableStateOf<Info?>(null) }
    var loading by remember { mutableStateOf(false) }
    var err by remember { mutableStateOf<String?>(null) }
    var mode by rememberSaveable { mutableStateOf("video") }
    val ready by Engine.ready.collectAsStateWithLifecycle()
    val engineErr by Engine.error.collectAsStateWithLifecycle()
    val engineUpd by Engine.updating.collectAsStateWithLifecycle()
    val vq by Prefs.videoQuality.collectAsStateWithLifecycle()
    val ak by Prefs.audioKbps.collectAsStateWithLifecycle()

    fun analyze() {
        val u = url.trim(); if (u.isEmpty()) return
        loading = true; err = null; info = null
        scope.launch {
            try {
                while (!Engine.ready.value || Engine.updating.value) { if (Engine.error.value != null) error(Engine.error.value!!); kotlinx.coroutines.delay(200) }
                info = Ytdl.info(ctx, u)
            } catch (e: Throwable) {
                err = (e.message ?: e.toString()).lines().lastOrNull { it.contains("ERROR") }?.replace("ERROR: ", "") ?: e.message
            }
            loading = false
        }
    }

    fun enqueue(items: List<Pair<String, String>>, thumb: String?) {
        val q = if (mode == "audio") ak else vq
        items.forEach { (u, t) -> Jobs.add(Job(url = u, title = t, thumb = thumb, mode = mode, quality = q)) }
        DownloadService.start(ctx)
        Toast.makeText(ctx, if (items.size == 1) "Adicionado à fila" else "${items.size} itens na fila", Toast.LENGTH_SHORT).show()
        url = ""; info = null
        onQueued()
    }

    LaunchedEffect(sharedUrl) {
        if (sharedUrl != null) { url = sharedUrl; onShared(); analyze() }
    }

    Column(Modifier.fillMaxSize().verticalScroll(rememberScrollState()).padding(16.dp)) {
        if (ready && engineUpd) {
            Text("Atualizando o motor de downloads (yt-dlp)…", color = Muted, style = MaterialTheme.typography.bodySmall)
            LinearProgressIndicator(Modifier.fillMaxWidth().padding(vertical = 8.dp))
        }
        if (!ready) {
            Text(
                engineErr?.let { "Falha ao preparar o motor: $it" } ?: "Preparando o motor de downloads (só demora na 1ª vez)…",
                color = if (engineErr != null) Accent2 else Muted, style = MaterialTheme.typography.bodySmall
            )
            if (engineErr == null) LinearProgressIndicator(Modifier.fillMaxWidth().padding(vertical = 8.dp))
        }
        OutlinedTextField(
            value = url, onValueChange = { url = it; info = null; err = null },
            modifier = Modifier.fillMaxWidth(),
            placeholder = { Text("Cole o link do vídeo, música ou playlist") },
            singleLine = true,
            trailingIcon = {
                if (url.isEmpty()) IconButton({
                    val cm = ctx.getSystemService(ClipboardManager::class.java)
                    url = cm.primaryClip?.getItemAt(0)?.coerceToText(ctx)?.toString()?.trim() ?: ""
                    if (url.isNotEmpty()) analyze()
                }) { Icon(Icons.Filled.Create, "Colar") }
                else IconButton({ url = ""; info = null; err = null }) { Icon(Icons.Filled.Close, "Limpar") }
            }
        )
        Spacer(Modifier.height(8.dp))
        Text("Dica: em qualquer app, toque em Compartilhar → Capta.", color = Muted, style = MaterialTheme.typography.bodySmall)
        Spacer(Modifier.height(14.dp))

        Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            FilterChip(mode == "video", { mode = "video" }, { Text("Vídeo") })
            FilterChip(mode == "audio", { mode = "audio" }, { Text("MP3") })
        }
        Spacer(Modifier.height(8.dp))
        if (mode == "video") {
            val opts = listOf("best" to "Melhor", "2160" to "4K", "1440" to "2K", "1080" to "1080p", "720" to "720p", "480" to "480p", "360" to "360p")
            ChipRow(opts, vq) { Prefs.setVideoQuality(it) }
            info?.heights?.takeIf { it.isNotEmpty() }?.let {
                Text("Disponível até ${it.first()}p", color = Muted, style = MaterialTheme.typography.bodySmall)
            }
        } else {
            ChipRow(listOf("320" to "320 kbps", "256" to "256", "192" to "192", "128" to "128"), ak) { Prefs.setAudioKbps(it) }
        }
        Spacer(Modifier.height(14.dp))

        Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            OutlinedButton(onClick = { analyze() }, enabled = url.isNotBlank() && !loading) { Text("Analisar") }
            Button(
                onClick = {
                    val i = info
                    if (i != null && i.entries.isNotEmpty()) enqueue(i.entries, null)
                    else enqueue(listOf(url.trim() to (i?.title ?: url.trim())), i?.thumb)
                },
                enabled = url.isNotBlank() && !loading,
            ) {
                Text(
                    when {
                        info?.entries?.isNotEmpty() == true -> "Baixar ${info!!.entries.size} itens"
                        mode == "audio" -> "Baixar MP3"
                        else -> "Baixar vídeo"
                    }
                )
            }
        }

        if (loading) LinearProgressIndicator(Modifier.fillMaxWidth().padding(top = 16.dp))
        err?.let { Text(it, color = Accent2, modifier = Modifier.padding(top = 16.dp)) }
        info?.let { InfoCard(it) }
    }
}

@Composable
private fun ChipRow(opts: List<Pair<String, String>>, sel: String, onSel: (String) -> Unit) {
    Row(Modifier.horizontalScrollCompat(), horizontalArrangement = Arrangement.spacedBy(6.dp)) {
        opts.forEach { (v, l) -> FilterChip(sel == v, { onSel(v) }, { Text(l) }) }
    }
}

@Composable
private fun Modifier.horizontalScrollCompat(): Modifier =
    this.then(Modifier.horizontalScroll(rememberScrollState()))

@Composable
private fun InfoCard(i: Info) {
    Card(Modifier.fillMaxWidth().padding(top = 16.dp), colors = CardDefaults.cardColors(containerColor = CardC)) {
        i.thumb?.let { NetImage(it, Modifier.fillMaxWidth().aspectRatio(16f / 9f)) }
        Column(Modifier.padding(12.dp)) {
            Text(i.title, fontWeight = FontWeight.SemiBold, maxLines = 3, overflow = TextOverflow.Ellipsis)
            val meta = listOfNotNull(i.uploader, i.duration?.let { fmtDur(it) },
                if (i.entries.isNotEmpty()) "${i.entries.size} itens" else null).joinToString(" · ")
            if (meta.isNotEmpty()) Text(meta, color = Muted, style = MaterialTheme.typography.bodySmall)
        }
    }
}

/* ---------------- Downloads ---------------- */

@Composable
private fun JobsScreen() {
    val ctx = LocalContext.current
    val jobs by Jobs.list.collectAsStateWithLifecycle()
    if (jobs.isEmpty()) {
        Box(Modifier.fillMaxSize(), contentAlignment = Alignment.Center) {
            Text("Nenhum download ainda", color = Muted)
        }
        return
    }
    Column {
        Row(Modifier.fillMaxWidth().padding(horizontal = 16.dp), horizontalArrangement = Arrangement.End) {
            TextButton({ Jobs.clearFinished() }) { Text("Limpar concluídos") }
        }
        LazyColumn(contentPadding = PaddingValues(start = 16.dp, end = 16.dp, bottom = 16.dp),
            verticalArrangement = Arrangement.spacedBy(10.dp)) {
            items(jobs, key = { it.id }) { j -> JobRow(j, ctx) }
        }
    }
}

@Composable
private fun JobRow(j: Job, ctx: android.content.Context) {
    var showErr by remember { mutableStateOf(false) }
    if (showErr) ErrorDialog(j) { showErr = false }
    Card(colors = CardDefaults.cardColors(containerColor = CardC),
        modifier = Modifier.fillMaxWidth().clickable(enabled = j.status == "done" || j.status == "error") {
            if (j.status == "done") openFile(ctx, j) else showErr = true
        }) {
        Row(Modifier.padding(10.dp), verticalAlignment = Alignment.CenterVertically) {
            Box(Modifier.size(width = 96.dp, height = 54.dp).clip(RoundedCornerShape(8.dp)).background(Panel),
                contentAlignment = Alignment.Center) {
                if (j.thumb != null) NetImage(j.thumb, Modifier.fillMaxSize())
                else Text(if (j.mode == "audio") "♪" else "▶", color = Muted)
            }
            Spacer(Modifier.width(10.dp))
            Column(Modifier.weight(1f)) {
                Text(j.title, maxLines = 2, overflow = TextOverflow.Ellipsis, style = MaterialTheme.typography.bodyMedium)
                val label = when (j.status) {
                    "running" -> "${j.stage} ${(j.progress * 100).toInt()}%"
                    "queued" -> "Na fila"
                    "done" -> "Concluído · ${if (j.mode == "audio") "MP3" else "Vídeo"} · toque para abrir"
                    "canceled" -> "Cancelado"
                    else -> "Erro: ${j.error ?: ""} · toque para detalhes"
                }
                Text(label, color = if (j.status == "error") Accent2 else Muted,
                    style = MaterialTheme.typography.bodySmall, maxLines = 3, overflow = TextOverflow.Ellipsis)
                if (j.status == "running") LinearProgressIndicator(
                    progress = { j.progress }, modifier = Modifier.fillMaxWidth().padding(top = 4.dp))
            }
            when (j.status) {
                "running", "queued" -> IconButton({ DownloadService.cancel(ctx, j.id) }) { Icon(Icons.Filled.Close, "Cancelar") }
                "error", "canceled" -> IconButton({
                    Jobs.update(j.id, persist = true) { it.copy(status = "queued", error = null, progress = 0f, stage = "Na fila") }
                    DownloadService.start(ctx)
                }) { Icon(Icons.Filled.Refresh, "Tentar de novo") }
                else -> IconButton({ Jobs.remove(j.id) }) { Icon(Icons.Filled.Delete, "Remover da lista") }
            }
        }
    }
}

@Composable
private fun ErrorDialog(j: Job, onClose: () -> Unit) {
    val ctx = LocalContext.current
    val ver by Engine.version.collectAsStateWithLifecycle()
    val report = buildString {
        appendLine("Capta ${BuildConfig.VERSION_NAME} · Android ${Build.VERSION.RELEASE} · ${Build.SUPPORTED_ABIS.firstOrNull()} · yt-dlp $ver")
        appendLine("Link: ${j.url}")
        appendLine("Erro: ${j.error ?: ""}")
        j.detail?.let { appendLine(); append(it) }
    }
    AlertDialog(
        onDismissRequest = onClose,
        title = { Text("Detalhes do erro") },
        text = { Text(report, style = MaterialTheme.typography.bodySmall, modifier = Modifier.verticalScroll(rememberScrollState())) },
        confirmButton = {
            Button({
                ctx.getSystemService(ClipboardManager::class.java)
                    .setPrimaryClip(android.content.ClipData.newPlainText("Erro do Capta", report))
                Toast.makeText(ctx, "Copiado", Toast.LENGTH_SHORT).show()
            }) { Text("Copiar") }
        },
        dismissButton = { TextButton(onClose) { Text("Fechar") } },
    )
}

private fun openFile(ctx: android.content.Context, j: Job) {
    val uri = j.fileUri ?: return
    try {
        ctx.startActivity(Intent(Intent.ACTION_VIEW).setDataAndType(Uri.parse(uri), j.mime ?: "*/*")
            .addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION or Intent.FLAG_ACTIVITY_NEW_TASK))
    } catch (e: Exception) {
        Toast.makeText(ctx, "Nenhum app para abrir este arquivo. Ele está em Download/Capta.", Toast.LENGTH_LONG).show()
    }
}

/* ---------------- Ajustes ---------------- */

@Composable
private fun SettingsScreen() {
    val ctx = LocalContext.current
    val scope = rememberCoroutineScope()
    val check by Prefs.checkUpdates.collectAsStateWithLifecycle()
    val engineVer by Engine.version.collectAsStateWithLifecycle()
    var engineMsg by remember { mutableStateOf("") }
    var updMsg by remember { mutableStateOf("") }
    var updating by remember { mutableStateOf(false) }
    var checkKey by remember { mutableIntStateOf(0) }

    Column(Modifier.fillMaxSize().verticalScroll(rememberScrollState()).padding(16.dp),
        verticalArrangement = Arrangement.spacedBy(10.dp)) {
        Section("Arquivos")
        Text("Os downloads ficam em Download/Capta, no armazenamento do aparelho.", color = Muted)

        Section("Atualizações do Capta")
        Row(verticalAlignment = Alignment.CenterVertically) {
            Text("Procurar nova versão ao abrir", Modifier.weight(1f))
            Switch(check, { Prefs.setCheckUpdates(it) })
        }
        OutlinedButton({ updMsg = "Procurando…"; checkKey++ }) { Text("Procurar agora") }
        if (updMsg.isNotEmpty()) Text(updMsg, color = Muted, style = MaterialTheme.typography.bodySmall)
        if (checkKey > 0) key(checkKey) { UpdatePrompt(manual = true, onResult = { updMsg = it }) }

        Section("Motor de downloads")
        Text("yt-dlp ${engineVer.ifEmpty { "…" }}", color = Muted)
        OutlinedButton(enabled = !updating, onClick = {
            updating = true; engineMsg = "Atualizando…"
            scope.launch {
                engineMsg = try {
                    val st = withContext(Dispatchers.IO) {
                        YoutubeDL.getInstance().updateYoutubeDL(ctx, YoutubeDL.UpdateChannel._STABLE)
                    }
                    Engine.refreshVersion(ctx)
                    if (st == YoutubeDL.UpdateStatus.ALREADY_UP_TO_DATE) "Já está na versão mais nova." else "Atualizado."
                } catch (e: Throwable) { "Falhou: ${e.message}" }
                updating = false
            }
        }) { Text("Atualizar motor (yt-dlp)") }
        Text("Os sites mudam com frequência. Se algum link parar de funcionar, atualize o motor.",
            color = Muted, style = MaterialTheme.typography.bodySmall)
        if (engineMsg.isNotEmpty()) Text(engineMsg, color = Muted, style = MaterialTheme.typography.bodySmall)

        Section("Sobre")
        Text("Capta ${BuildConfig.VERSION_NAME} para Android. Software livre (GPL-3.0), sem relação com nenhum site ou serviço de vídeo.", color = Muted)
        Text("Você é responsável pelo que baixa e por respeitar direitos autorais e os termos de cada site.",
            color = Muted, style = MaterialTheme.typography.bodySmall)
        if (Updater.enabled) TextButton({
            ctx.startActivity(Intent(Intent.ACTION_VIEW, Uri.parse("https://github.com/${BuildConfig.UPDATE_REPO}")))
        }) { Text("Código-fonte e licenças") }
    }
}

@Composable
private fun Section(t: String) {
    Text(t, fontWeight = FontWeight.SemiBold, modifier = Modifier.padding(top = 8.dp))
}

/* ---------------- Diálogos ---------------- */

@Composable
private fun TermsDialog() {
    val act = LocalContext.current as? ComponentActivity
    AlertDialog(
        onDismissRequest = {},
        title = { Text("Antes de começar") },
        text = {
            Text(
                "O Capta é uma ferramenta para baixar mídia que você tem direito de baixar: conteúdo seu, de domínio público, " +
                    "com licença livre ou para uso pessoal onde a lei permite.\n\n" +
                    "Você é o único responsável pelo que baixa e pelo uso que faz dos arquivos, incluindo respeitar direitos " +
                    "autorais e os termos de uso de cada site. O Capta não hospeda, não distribui e não é afiliado a nenhum site ou serviço."
            )
        },
        confirmButton = { Button({ Prefs.acceptTerms() }) { Text("Entendi e concordo") } },
        dismissButton = { TextButton({ act?.finish() }) { Text("Sair") } },
    )
}

/** Ao abrir (ou ao tocar em "Procurar agora"): se houver versão nova, pergunta se quer atualizar. */
@Composable
private fun UpdatePrompt(manual: Boolean = false, onResult: (String) -> Unit = {}) {
    val ctx = LocalContext.current
    val scope = rememberCoroutineScope()
    var rel by remember { mutableStateOf<Release?>(null) }
    var progress by remember { mutableStateOf<Float?>(null) }
    var checked by rememberSaveable { mutableStateOf(false) }

    LaunchedEffect(manual) {
        if (!manual && (checked || !Prefs.checkUpdates.value || !Updater.enabled)) return@LaunchedEffect
        checked = true
        if (!Updater.enabled) { onResult("Esta cópia não tem um endereço de atualização configurado."); return@LaunchedEffect }
        val r = runCatching { Updater.latest() }.getOrNull()
        when {
            r == null -> onResult("Sem conexão com o GitHub agora.")
            !Updater.isNewer(r.version) -> onResult("Você já está na versão mais nova (${BuildConfig.VERSION_NAME}).")
            !manual && Prefs.skipVersion == r.version -> onResult("")
            else -> { rel = r; onResult("Nova versão ${r.version} disponível.") }
        }
    }

    val r = rel ?: return
    if (progress != null) {
        AlertDialog(onDismissRequest = {}, title = { Text("Baixando atualização…") },
            text = { LinearProgressIndicator(progress = { progress!! }, modifier = Modifier.fillMaxWidth()) },
            confirmButton = {})
        return
    }
    AlertDialog(
        onDismissRequest = { rel = null },
        title = { Text("Nova versão do Capta: ${r.version}") },
        text = {
            Column(Modifier.verticalScroll(rememberScrollState())) {
                Text("Você está na versão ${BuildConfig.VERSION_NAME}. Quer atualizar agora?")
                if (r.notes.isNotBlank()) {
                    Spacer(Modifier.height(10.dp))
                    Text("Novidades:", color = Muted)
                    Text(r.notes, style = MaterialTheme.typography.bodySmall)
                }
            }
        },
        confirmButton = {
            Button({
                if (r.apkUrl == null) {
                    ctx.startActivity(Intent(Intent.ACTION_VIEW, Uri.parse(r.page))); rel = null; return@Button
                }
                progress = 0f
                scope.launch {
                    try {
                        val apk = Updater.download(ctx, r) { progress = it }
                        progress = null; rel = null
                        if (!Updater.install(ctx, apk))
                            Toast.makeText(ctx, "Permita \"instalar apps\" para o Capta e toque em Atualizar de novo.", Toast.LENGTH_LONG).show()
                    } catch (e: Throwable) {
                        progress = null
                        Toast.makeText(ctx, "Atualização falhou: ${e.message}", Toast.LENGTH_LONG).show()
                    }
                }
            }) { Text("Atualizar") }
        },
        dismissButton = {
            Row {
                TextButton({ Prefs.skipVersion = r.version; rel = null }) { Text("Pular") }
                TextButton({ rel = null }) { Text("Depois") }
            }
        },
    )
}

/* ---------------- utilidades ---------------- */

private val thumbCache = LruCache<String, Bitmap>(40)

@Composable
private fun NetImage(url: String, modifier: Modifier) {
    val bmp by produceState(thumbCache.get(url), url) {
        if (value == null) value = withContext(Dispatchers.IO) {
            runCatching {
                val c = URL(url).openConnection().apply { connectTimeout = 10000; readTimeout = 15000 }
                c.getInputStream().use { BitmapFactory.decodeStream(it) }?.also { thumbCache.put(url, it) }
            }.getOrNull()
        }
    }
    bmp?.let { Image(it.asImageBitmap(), null, modifier, contentScale = ContentScale.Crop) }
        ?: Box(modifier.background(Panel))
}

private fun fmtDur(s: Long): String {
    val h = s / 3600; val m = s % 3600 / 60; val x = s % 60
    return if (h > 0) "%d:%02d:%02d".format(h, m, x) else "%d:%02d".format(m, x)
}
