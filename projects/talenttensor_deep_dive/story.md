# How TalentTensor Works

**Animated explainer script · Architecture and training deep dive**

Follow one fictional Python-and-AWS hiring brief from raw text to a decision. Use teal for the main computation and amber for boundaries, comparisons and unconfirmed evidence. The diagrams are schematic. Keep tensor dimensions, time and memory units visible when they matter.

The narration is adapted from the supplied handbook snapshot. The companion [coverage index](coverage.md) maps the scenes to the handbook, including all 57 questions and the historical appendix.

## 1. A hiring puzzle

### 01 · 00:01 · Two lines, one missing fact

**Visual direction.** Move the highlight through the stages.

**On screen.** Python · 5 years required · Python · 6 years documented · AWS · evidence missing

**Narration**

A teammate slides two lines across the desk. The brief asks for five years of Python and experience running systems on AWS. The résumé documents six years of Python, but says only that the candidate worked on a cloud migration. Is that enough? We can underline Python in green. What color do we give AWS? Amber, for evidence missing. It would be a mistake to use red for “the candidate has never done it.” A résumé doesn't tell us everything a person knows.

Talent Tensor is designed to help structure this kind of reading. The example is fictional, including any model outputs we sketch. We'll follow the same question into a small language model, lay out its thirty blocks, and see how they learn. Finally we'll ask what evidence would let us trust its score. The handbook describes a configured design, implemented paths, estimates and experiments. We'll keep each claim attached to the kind of evidence behind it.

### 02 · 00:59 · One backbone, several jobs

**Visual direction.** Reveal the related paths as the narration introduces them.

**On screen.** A résumé and hiring brief pass through one shared Transformer. Three animated paths lead to relevance, structured extraction, and classification.

**Narration**

Relevance takes a hiring query and a candidate record together. Change the role from backend engineering to database administration and the same résumé can receive a different score. Extraction puts the résumé into a structured record. For our example it can return Python, six years, and a cloud migration, without filling in the provider. Classification uses the same token interface for selected labels. Dedicated task markers tell the same decoder which operation to perform.

A conventional ranker or a small cross encoder is worth comparing for scoring alone. This decoder can score and generate structured answers with shared weights. Scratch training gives the project control over the tokenizer, attention pattern and output contract. Fine tuning a pretrained model like Qwen three point five four B may reach usable quality sooner. The design asks whether the smaller model can deliver enough task quality at lower repeated inference cost. Baselines are how we answer that.

### 03 · 02:04 · From two repositories to an answer

**Visual direction.** Move the highlight through the stages.

**On screen.** Data preparation · Packed token shards · Train and calibrate · Serve

**Narration**

First comes the data preparation repository. Its job is to turn resumes, job descriptions and other text into validated, versioned training material. Separate raw material from released artifacts. Normalize and redact where applicable, remove duplicates, coordinate split membership, and pack examples with stable identities. The shard digest identifies the prepared data used by a run. A different digest can mean a different experiment even if the trainer settings match.

The model repository consumes the packer output. Its model config specifies tensor shapes. Its stage configs specify which data, objective and checkpoint are used. After training, validation fits the decision policy. At serving time the same tokenizer and prompt builder feed the model. Keep this chain visible in the corner while we zoom into each link. An apparently tiny mismatch in a token map or split can invalidate a much larger training run.

## 2. From letters to vectors

### 04 · 03:06 · Watch the tokenizer learn a merge

**Visual direction.** Highlight the pieces in reading order.

**On screen.** Characters · Recurring pairs · Learned pieces · Integer IDs

**Narration**

Start with the words Python services. Imagine isolating small pieces, counting neighboring pairs across a corpus, and merging frequent neighbors. Repeat and you build a vocabulary that can spend a single slot on common fragments. This is the idea behind byte pair encoding. Talent Tensor uses a thirty two thousand entry Sentence Piece B P E vocabulary. Frequent terms can fit in a few pieces, while a rare tool name can be built out of pieces the model has seen.

The little pieces on screen are schematic. A real token breakdown comes from the saved tokenizer, and word boundaries, spaces and punctuation can be encoded inside pieces. B P E makes successive merges. WordPiece chooses merges by a different scoring rule. Unigram starts with candidate pieces and prunes them under a probabilistic model. Character and byte approaches keep the vocabulary small and tend to spend more positions. Byte fallback gives unusual input a representation even if the main learned pieces do not cover it.

### 05 · 04:13 · Test the tokenizer before training

**Visual direction.** Move the highlight through the stages.

**On screen.** Multilingual names · Rare skill names · PDF text · Round-trip checks

**Narration**

A tokenizer decides how much of a document fits before the first transformer block runs. Let unfamiliar job titles or technical identifiers split into many tiny pieces and the same record consumes more of the context. The vocabulary has a budget. Giving many slots to rare skills can reduce space for common pieces in other languages. Once a model has learned what each integer means, changing the vocabulary order without moving the associated rows scrambles its dictionary.

Test typical and upper percentile tokens per résumé, job description and language. Inspect rare tool names, Unicode, mixed scripts, whitespace, long PDFs and corrupted text. Decode after encoding and check against the intended normalization. Look at fallbacks, special marker collisions and how many documents are truncated. Placeholder fields for names, emails, phones and URLs should stay consistent with the data preparation and the saved vocabulary. These tests tell us about segmentation and coverage. The downstream benchmark tells us how well the model uses those pieces.

### 06 · 05:24 · The punctuation that drives the model

**Visual direction.** Highlight the pieces in reading order.

**On screen.** Task relevance · Query · Candidate · Answer

**Narration**

Start with the beginning of sequence marker. Add the relevance task marker and the query marker, then the brief. Add the candidate marker, the résumé and the answer marker. The answer region is where the labeled result belongs. For extraction, switch to the extraction task marker and the résumé marker. Classification has its own task marker. The two verdicts, the opening and closing think markers, and a separator round out the twelve task control tokens alongside the standard beginning, end and padding markers.

Their strings and integer IDs must match in the packer and the server. Even if padding shares an end token ID, its mask must describe padding. The relevance builder caps the query at two thousand forty eight tokens. It reserves space for fixed markers and the suffix before allocating the rest to the candidate, and rejects a request with fewer than sixteen positions left for the candidate. The answer train mask excludes the prompt through the answer marker. End of sequence helps teach the generated answer where to stop.

### 07 · 06:33 · Find one row, then move a vector

**Visual direction.** Sweep a highlight through the rows while the shapes appear below.

**On screen.** E: 32,000 × 1,024 · IDs: B × T · Hidden: B × T × 1,024

**Narration**

Think of the learned embedding as a giant table. Token thirteen points to row thirteen, whichever piece the real tokenizer assigned there. Each row contains one thousand twenty four numbers. For a batch of B sequences, each T positions long, the integer array has B by T entries. Gathering the embedding rows adds a hidden axis. The hybrid preset multiplies the input embeddings by the square root of the hidden width, which here is thirty two, setting the input scale before the first block.

Each vocabulary piece starts with the same learned row wherever it appears. Layer outputs add context. The vector for “cloud” can change depending on whether the résumé says cloud engineer or cloud certification. A pooled résumé vector for retrieval would be a separate design. This model scores using the contextual hidden state at the answer boundary.

### 08 · 07:29 · The table does double duty

**Visual direction.** Sweep a highlight through the rows while the shapes appear below.

**On screen.** 32,768,000 weights · Row lookup · Hidden · E transposed · Vocabulary logits

**Narration**

Multiply each final hidden vector by the transpose of the same embedding table. The result contains a logit for each of thirty two thousand possible next tokens. Weight tying reuses all thirty two million, seven hundred sixty eight thousand entries instead of learning another equally sized table. The fast classifier needs just two rows of that table, so it can take two dot products and leave the full vocabulary projection unused on that path.

The table is about nine point four percent of all model parameters. Its BF sixteen weights occupy sixty two and a half mebibytes. A single full sixty four K sequence of hidden vectors occupies one hundred twenty eight mebibytes at that precision, before forward workspaces and any extra training activations. More vocabulary entries add rows. Changing the hidden width ripples outward into attention and feed forward projections. Untying the output would buy separate parameters at the cost of another full table.

## 3. Take one transformer block apart

### 09 · 08:33 · What the thirty blocks contain

**Visual direction.** Reveal the blocks in groups of six. Teal is local and amber is global.

**On screen.** 5 local blocks + 1 global · Repeat × 5 · Final RMSNorm

**Narration**

Watch the hidden stream pass through thirty blocks. Five local blocks are followed by one global block, and that six block group repeats five times. Each block uses the same structural recipe, with its own learned weights. At the end, a final root mean square normalization conditions the output. The model is a dense, causal, decoder only transformer. The positions are processed in parallel during training or prefill, under a mask that blocks future positions.

Dense means all thirty blocks transform the stream. Grouped query heads share keys and values within attention. The gating inside the feed forward layer multiplies channels. Neither is expert routing. An encoder can read both directions for a stand alone classification task. An encoder decoder separates input encoding from output decoding. Here one autoregressive backbone lets us both compute a verdict from a prefix and carry on into generated JSON.

### 10 · 09:34 · The residual highway

**Visual direction.** Reveal the related paths as the narration introduces them.

**On screen.** Hidden stream · Attention branch + residual · GeGLU branch + residual

**Narration**

Follow a single input vector. Make a normalized copy, use it for attention, normalize the attention result, and add that result back to the untouched stream. Then make another normalized copy of the updated stream, send it into the feed forward network, normalize that result, and add it back again. This pre and post pattern is commonly called sandwich normalization. The skip paths preserve an additive route that gradients can follow across depth.

Root mean square normalization computes the square, averages over channels, and divides by the square root of that average plus a small stabilizer. It has learned scaling and does not subtract the mean as layer normalization does. The aim is to control scale without erasing direction. Separate query and key normalization controls the projected head vectors before attention, helping keep the dot product logits well behaved.

### 11 · 10:32 · Split the fused projection

**Visual direction.** Sweep a highlight through the rows while the shapes appear below.

**On screen.** X: B × T × 1,024 · QKV: B × T × 1,536 · Q: 8 × 128 / K, V: 2 × 128 each

**Narration**

The matrix on screen accepts one thousand twenty four channels and emits one thousand five hundred thirty six. Split the output into a query group of one thousand twenty four, a key group of two hundred fifty six, and a value group of two hundred fifty six. Reshape and rearrange the axes. Queries become B by eight by T by one hundred twenty eight. Keys and values each become B by two by T by one hundred twenty eight.

A query asks which previous positions contain useful information. A key is the address used to calculate a match. A value carries the information we mix. These are learned projections of the same incoming hidden stream. A query from near the answer marker can assign some weight to “six years,” some to “Python,” and some to “cloud.” Its attention output is one hundred twenty eight channels. Put eight outputs side by side to get one thousand twenty four, then apply the output projection so the result can be added to the residual stream.

### 12 · 11:36 · Attention, calculated one row at a time

**Visual direction.** Scan both causal masks from top to bottom. Amber marks the current query row.

**On screen.** Query · Key · Divide by √128 · Mask · Softmax · Weighted Values

**Narration**

For a chosen query head and position, take the dot product with each allowed key. Divide by the square root of the head dimension. Mask out illegal positions before applying softmax. Softmax turns the remaining scores into positive weights that sum to one. Multiply each value vector by its weight and add. This is one row of scaled dot product attention.

Picture the matrix with query positions down the left and key positions across the top. When the query moves down a row, one more past token becomes available. Future positions stay dark. Restrict the history to the last one thousand twenty four positions and the lit triangular area becomes a band near the diagonal. A global layer keeps the whole causal triangle. Inspecting an attention weight can tell us where one head looked in this illustrative calculation. The benchmark still has to establish whether the decision used the right evidence.

### 13 · 12:35 · Eight queries, two sets of keys and values

**Visual direction.** Show eight query heads connecting to two shared key/value groups.

**On screen.** 8 Query heads · 2 Key / Value heads · 4 queries share each pair

**Narration**

Imagine four readers working from one set of reference sheets, and another four working from a second set. The readers ask different questions. They share the sheets. With eight query heads split into groups of four, two key value heads supply the matching key and value vectors. Ordinary eight head multihead attention would keep eight such heads. A one head multiquery model would share a single pair across all eight.

Relative to ordinary multihead attention, the two heads need one quarter of the persistent key value storage at matched dimensions. Multiquery would use an eighth. The query heads still make their own comparisons, so sharing doesn't divide all attention operations by four. The normal next token or supervised gradient trains these projections. Native masked grouped attention can avoid materializing four copies of each pair. When a kernel fails its shape or backward probe, expanding keys and values lets a compatible fallback perform the same calculation.

### 14 · 13:39 · Position is a turn, not another row

**Visual direction.** Rotate the two arrows. Hold the relative angle during the common turn.

**On screen.** Q and K pairs · Rotate by position · Local base 10,000 / Global base 1,000,000

**Narration**

Draw two arrows on the plane. The model groups the coordinates of each query and key into pairs like these. For each pair it computes an angle from token position and a frequency. Rotate the query and key before taking their dot product. Moving both positions by the same amount cancels the common rotation. The angular difference lets the score depend on their relative positions. Values are not rotated by this operation.

Talent Tensor uses rotary frequencies with base ten thousand in local layers and one million in global layers. The base changes how quickly different coordinate pairs rotate. The position signal lives in the attention calculation. A learned absolute position table would use a separate row for every position. Rotary embeddings instead compute angles from a formula, so adding positions doesn't add trainable rows. Training and testing still have to establish that the model can use the new distances.

### 15 · 14:41 · GeGLU makes the channels interact

**Visual direction.** Reveal the related paths as the narration introduces them.

**On screen.** 1,024 · Gate 2,560 + Up 2,560 · GELU(gate) × Up · 1,024

**Narration**

Attention mixes information between tokens. The feed forward network transforms the channels of each token. Take another one thousand twenty four number vector. A combined projection produces five thousand one hundred twenty channels. Split it in two. Apply the tanh approximation to the GELU activation on the gate half. Multiply the resulting gate and the up half coordinate by coordinate. Project the two thousand five hundred sixty element result down to one thousand twenty four.

Visualize a gate value close to zero turning down a channel, while other channels pass more strongly. This is a smooth operation learned end to end. It runs on each token and at every layer. Because there are three large matrices at these widths, the feed forward network holds most of the weights. With multiple experts the architecture would have separately parameterized branches and a learned routing choice, which has different utilization and parallelism concerns.

### 16 · 15:41 · Where all 347,472,384 numbers live

**Visual direction.** Grow each bar to its value on a shared linear scale.

**On screen.** GeGLU 235.9M = 235.9 · Attention 78.6M = 78.6 · Tied vocabulary 32.8M = 32.8 · Norms 0.13M = 0.132

**Narration**

Count the entries of the fused query key value matrix and the output matrix. One thousand twenty four times one thousand five hundred thirty six, plus one thousand twenty four squared, gives two million six hundred twenty one thousand four hundred forty attention weights per block. The fused gate and up matrix and the down matrix add seven million eight hundred sixty four thousand three hundred twenty. The normalization scales add four thousand three hundred fifty two per block.

Multiply by thirty. Add the shared embedding and the final one thousand twenty four normalization scales. The exact total is three hundred forty seven million, four hundred seventy two thousand, three hundred eighty four. About two thirds are in the feed forward networks. Compare the twelve point six million smoke model, the hundred fifty three million smaller preset, the default, and the six hundred forty three million larger preset. The repository also includes a near size all global control with twenty eight layers. A thirty layer matched thought experiment is a separate comparison. More heads or higher width can help, but require controlled cost and quality measurements.

### 17 · 16:55 · A shortcut from position 2,000 to 55,000

**Visual direction.** Reveal the blocks in groups of six. Teal is local and amber is global.

**On screen.** 2,000 · Python evidence · Local neighborhoods · Global causal bridge · 55,000 · Answer

**Narration**

Return to the résumé. Suppose supporting evidence appears near position two thousand and the answer marker is at fifty five thousand. A single local layer can only directly read its recent window. Each local layer can carry forward representations its predecessors have already mixed, but accessing a very distant position through only these layers takes a long route. A global layer makes a direct causal connection possible. Five global layers place these chances regularly through the network, with a global layer at the very end.

A sixty four K context defines up to sixty five thousand five hundred thirty six total positions. Increasing the limit to one hundred twenty eight K would require checking positional behavior, training distribution, masks, cache, kernels, real serving capacity and long distance accuracy. We could test headwise or elementwise attention gates, value residual connections, or no positional encoding in global layers. The handbook records these as disabled ablation switches. Each changes the computation and the current Gemma three compatible GGUF exporter cannot represent those variants without further work.

## 4. Follow the verdict out of the model

### 18 · 18:12 · Fast mode needs two logits

**Visual direction.** Reveal the related paths as the narration introduces them.

**On screen.** Answer hidden state · Relevant logit / Not-relevant logit · Sigmoid gap ÷ temperature

**Narration**

We have reached the answer marker. Take the last hidden vector and compute just the two verdict dot products in single precision. Subtract the not relevant logit from the relevant logit, divide by a positive temperature and apply a sigmoid. A positive gap points toward relevant. A zero gap is one half. Temperature controls how steeply the score moves away from one half. The decision threshold is a separate validation choice. With a fixed positive temperature the order of the logits is preserved.

The fast path takes one forward pass over the prompt. It doesn't decode a token by sampling the whole vocabulary, and it avoids the vocabulary projection at every earlier position. Score the same candidate against different queries and you can get different results because the hidden state is contextual. In our fictional diagram the AWS requirement remains unconfirmed. A production result must be judged against labeled evidence and a calibrated decision policy.

### 19 · 19:15 · Extraction, Explain, and Think

**Visual direction.** Reveal the related paths as the narration introduces them.

**On screen.** Shared backbone · Extract JSON / Explain a verdict / Think then decide

**Narration**

For extraction we start with the extraction and résumé markers. The model scores the vocabulary, emits one token, and then repeats with the new token in context until a stop condition. Braces, keys and values are all text tokens. The data packer's canonical answer schema and a validator enforce what the resulting fields mean. Our fictional JSON shouldn't list AWS from the job brief, or convert a vague cloud migration into a verified credential.

Explain extends the scored prompt into a short decision rationale. Think produces an explicitly bounded intermediate span, closes that span, then reads its verdict and can emit an explanation. The handbook's example trace checks Python before noting missing AWS evidence. We can teach the format with supervised targets. A plausible explanation may still be wrong, so evidence spans, schema checks, and human review matter. Under the configured path these phases can keep the original cache, avoiding a second prefill.

### 20 · 20:20 · How to remember a prefix cheaply

**Visual direction.** Cycle the write position in the local ring against the retained global history.

**On screen.** Prefill once · Local rolling buffer / Global history · Decode new positions

**Narration**

Imagine building a card index for each layer. In prefill we process the entire prefix. During generation we compute the new position's projections and reuse earlier keys and values. The local layers keep recent entries in in-place ring buffers. When the buffer fills, new keys and values replace the oldest entries. Global layers retain the whole prefix and the added tokens. The implementation tracks positions and row lengths, which matter when rows in a batch differ.

Per position per layer, two tensors times two heads times one hundred twenty eight channels times two bytes is one thousand twenty four bytes. Five full histories at sixty five thousand five hundred thirty six positions cost three hundred twenty mebibytes. Twenty five local windows of one thousand twenty four cost twenty five more. Together that's three hundred forty five. The same shape with thirty global layers holds nineteen hundred twenty mebibytes. That's about five point six times the cache storage. Batch growth, padding and runtime allocations still matter.

### 21 · 21:27 · The clock and the memory budget

**Visual direction.** Grow each bar to its value on a shared linear scale.

**On screen.** Hybrid KV · MiB = 345 · All-global KV · MiB = 1920

**Narration**

The context window counts all input and output positions. A think budget caps the generated intermediate text inside that window. At budget zero the fast path can read the verdict without generating a trace. One hundred twenty eight and two hundred fifty six make progressively more room. The latter is the handbook's provisional default. Five hundred twelve and one thousand twenty four are possible comparisons, with a cost in latency and a risk of repetition. Track decision quality as well as time and available space.

Persistent cache, attention scratch, and thinking tokens are three different quantities. A larger think budget lets decode take more steps. It doesn't introduce an extra memory bank. Fused attention can avoid writing the full square attention matrix to memory. At sixty four K, even one such BF sixteen matrix for one head would occupy eight gibibytes. Tiling saves that materialization. Global attention still has quadratic arithmetic as context grows.

## 5. Make the weights learn

### 22 · 22:31 · The next word is its own teacher

**Visual direction.** Trace the point along the negative log curve as target probability rises.

**On screen.** The candidate uses · Python · CE = −ln P(target)

**Narration**

At position one the model reads “The” and predicts “candidate.” At the next it reads the prefix “The candidate” and predicts “uses.” The target is the next token, or the input shifted one position. One packed window can provide thousands of such targets after masks and boundaries are applied. Causality prevents the target from leaking into the hidden state that predicts it. Teacher forcing means the prefix supplied at a position comes from the known text during training.

Cross entropy is the negative natural log of the probability assigned to the correct next token. Give Python twenty percent and the loss is about one point six one. Give it eighty percent and the loss is about zero point two two. As target probability climbs, the penalty falls. Sum or average the losses over eligible positions under the configured normalization. In supervised training the prompt still informs attention while only the selected answer positions supply targets.

### 23 · 23:31 · One step in slow motion

**Visual direction.** Move the highlight through the stages.

**On screen.** Initialize · Forward · Shift + CE · Backward · Reduce · Update

**Narration**

The model starts with every trainable tensor already allocated and randomly initialized as appropriate. It knows very little about the hiring example. A forward pass predicts; a backward pass computes how the loss changes with the weights. Micro batches accumulate gradients without holding the whole effective batch's activations simultaneously. Clip extreme gradients. In a two device run the replicas reduce their gradients for a consistent update. Through repeated updates we change the values, while the number of parameters stays fixed.

Muon applies Newton Schulz steps to eligible two dimensional transformer update matrices, with fused matrices split into logical query, key, value or gate and up pieces. Adam W updates embeddings, norms and other designated weights with adaptive moments and decoupled decay. Warmup, stable learning and decay govern the update magnitude. Stage one sets three hundred warmup steps and a fifteen percent decay fraction. NorMuon is an optional optimizer experiment. Compare loss, stability, update parity, memory and useful throughput against Muon plus Adam W and an Adam W control.

### 24 · 24:49 · How a 4K model learns the long route

**Visual direction.** Move the highlight through the stages.

**On screen.** Stage 1 · 4K · Stage 1b · 64K · Stage 2 · extraction · Stage 3 · relevance

**Narration**

The first stage starts from scratch, with four K training windows and a twelve billion token target. Some older notes said three billion. The executable configuration is the authority for this handbook. Twelve billion divided by five hundred twenty four thousand, two hundred eighty eight tokens per optimizer step is roughly twenty two thousand eight hundred eighty eight step budgets. Inspect intermediate checkpoints near three, six, and nine billion as suggested in the notes. These are checkpoints for observation.

The default continuation starts from stage one and adapts to longer sequences up to sixty four K with a half billion four K compute equivalent budget. An optional sixteen K bridge takes two hundred million compute equivalent tokens before that jump. To choose that branch, point long context initialization at the bridge's output; stages two and three still follow in the same order. Compare long context validation and costs with and without the bridge. The initial four K route spends training work on many cheaper short windows before paying for long attention and activations.

### 25 · 26:01 · What comes through the training window

**Visual direction.** Grow each bar to its value on a shared linear scale.

**On screen.** Résumé 50% = 50 · General 36.5% = 36.5 · Job text 12% = 12 · Knowledge 1.5% = 1.5

**Narration**

Stage one blends fifty percent résumés, twelve percent job descriptions, one point five percent knowledge text and thirty six point five percent general language. The recruitment material supplies domain patterns. General text supplies broader language practice. Training already pretrained weights on more unlabeled text is continued pretraining. This stage begins with fresh weights. Repetition increases the delivered token count but brings less novelty than new examples.

Stage two spends one point two billion compute equivalent tokens learning canonical extraction, with seventy five percent extraction, five percent classification and twenty percent language replay. Stage three's eight hundred million compute equivalent budget mixes forty five percent fast relevance, fifteen percent think relevance, twenty five percent extraction, five percent classification and ten percent replay. Use task markers and labeled answer targets for the supervised stages. Those compute equivalent budgets express work in a reference window; actual processed token counts can differ by sequence length and packing.

### 26 · 27:14 · Teach the decision without drowning it in prose

**Visual direction.** Reveal the related paths as the narration introduces them.

**On screen.** Next-token CE · Answer-only CE · 5× verdict / Soft labels / RankNet

**Narration**

A verbose explanation can contain many more tokens than the one verdict that matters. Answer only cross entropy masks out the prompt. Fivefold verdict weighting increases the importance of the label. Expected token normalization and capped task reweighting help balance the objectives. A small z loss, ten to the minus four times the squared log sum exp of the logits, reins in logit scale. Soft verdict cross entropy can blend judge labels with teacher confidence.

We can train the existing pair of verdict logits as a classifier. A separate binary head is an alternative with an extra interface. Optional RankNet penalizes reversed order for comparable candidates on the same query. Listwise ranking can learn over a whole slate and needs more involved batching. A consistency objective tests equivalent queries when we can define equivalence carefully. Keep cross entropy for generation and extraction. Choose extra objectives against the requirements they are meant to improve.

### 27 · 28:19 · More thought is a testable choice

**Visual direction.** Move the highlight through the stages.

**On screen.** Supervised traces · RankNet experiment · Optional DPO · Future reward experiments

**Narration**

In supervised think training, show the model a short checked reasoning span and a verdict and apply loss to the chosen answer tokens. That can teach a useful ordering such as “check each requirement, then decide.” A five hundred twelve token limit cannot supply a better checking procedure by itself. Sweep budgets and compare evidence fidelity, decision quality, repetition and latency.

Preference learning with D P O is a future option for chosen versus rejected answers. GRPO samples several outputs and learns from relative rewards. PPO is another family of policy updates. Such experiments need a defensible reward, actual rollouts and compute. A policy in reinforcement learning determines token selection probabilities. A kernel policy chooses an execution backend. The handbook configures no reinforcement learning stage, and it prioritizes supervised and ranking experiments first.

## 6. Count the work and fit it on hardware

### 28 · 29:21 · One billion operations is an amount of work

**Visual direction.** Grow each bar to its value on a shared linear scale.

**On screen.** Stage 1 · exaFLOPs = 31.8 · Historical example · exaFLOPs = 7.95

**Narration**

A FLOP is one floating point operation. A gigaflop is a billion of them. A teraflop per second is a rate. Multiply the number of tokens by operations per token to estimate total work. Divide actual useful tokens by useful throughput to estimate elapsed time, then add evaluation, checkpoints and interruptions. Rated GPU throughput leaves out memory traffic, launch overhead and time waiting for another card.

A common dense approximation for training is six times parameters times tokens. Attention also depends on sequence length. The handbook estimates two point six five gigaflops per token at four K. Multiply by twelve billion for about thirty one point eight exaflops, compared with seven point nine five for the old three billion example. Its matched sixty four K hybrid estimate uses about seventy six percent less computation than the all global design, roughly a factor of four point one. Measure actual throughput separately.

### 29 · 30:27 · The scaling rule is a reference point

**Visual direction.** Grow each bar to its value on a shared linear scale.

**On screen.** 5:1 = 1.74 · 20:1 = 6.95 · Configured = 12 · 50:1 = 17.38 · 100:1 = 34.75

**Narration**

The Chinchilla style reference is about twenty training tokens per parameter under a particular approximate pretraining objective. For this size that is about six point nine five billion tokens. The configured twelve billion gives about thirty four point five tokens per parameter. At five to one the budget is about one point seven four billion, at fifty to one it is about seventeen point three eight, and at one hundred to one about thirty four point seven five billion.

These are token presentations. A single document offers many prediction positions, and repeated presentations of one document are less diverse than new text. The ratio is useful as a pretraining comparison, with efficacy depending on data and objective. Supervised tuning, preferences and reward learning have different data and compute constraints. Judge a longer run by held out validation across tasks, with a check for memorization.

### 30 · 31:26 · Weights are only the first bill

**Visual direction.** Grow each bar to its value on a shared linear scale.

**On screen.** 4K · GiB = 10.5 · 8K · GiB = 16.3 · 16K · GiB = 27.9 · 32K · GiB = 51.1 · 64K · GiB = 97.5

**Narration**

Under BF sixteen inference, the weights take about zero point six five gibibytes and a single long persistent cache takes about zero point three four. Workspaces, allocation fragmentation, other processes, the display and prefill can raise the peak. The handbook calls sixty four K inference on the sixteen gigabyte card plausible and asks for real measurements across length and batch size.

During full weight training, reserve room for gradients, optimizer state and activations in addition to weights. The planning estimate is four point seven gibibytes for the base training tensors and roughly one point four five mebibytes per token for eager activations. The bars show approximate totals before other overheads. By sixty four K the eager estimate is ninety seven point five gibibytes. BF sixteen arithmetic, fused attention, chunked cross entropy and recomputation affect different parts of that bill. Checkpointing stores fewer forward intermediates by recomputing them on the backward path.

### 31 · 32:35 · Two unequal cards, one consistent update

**Visual direction.** Move the highlight through the stages.

**On screen.** Radeon PRO R9700 · 32 GB · Shared gradient update ← RX 9070 XT · 16 GB

**Narration**

Each card holds a full model replica. The Radeon AI PRO R ninety seven hundred has thirty two gigabytes and the RX ninety seventy XT has sixteen. Each device processes different examples, and their gradients are combined for the same update. Two address spaces don't become a single forty eight gigabyte cache or activation buffer. The smaller card can take shorter or fewer examples. The handbook describes lane specific sequence caps for the long context curriculum and measured per rank micro batch autotuning.

The pipeline balances useful work with measured compute speed. Waiting at a collective for a slower rank, extra launches and host copies can erase theoretical scaling. On an out of memory event, coordinate retry and reduce the offending budget so peers don't wait forever for a rank that stopped. Validate nonfinite gradient handling and loss spikes. Inspect sample order, dtype, data, kernel and learning rate when a previously stable run changes behavior. Compare a short interrupted and restored run against a continuous run.

### 32 · 33:46 · Ubuntu, Windows and the stopwatch

**Visual direction.** Reveal the related paths as the narration introduces them.

**On screen.** Same GPUs · Linux · RCCL / Native Windows · Gloo · Measure useful tokens per second

**Narration**

The handbook's auto backend uses the NCCL interface backed by RCCL on Linux, and Gloo on native Windows. The latter may stage gradients through host memory. The Linux ROCm stack can also enable compiler and attention kernel paths that are unavailable in a particular Windows build. W S L two is its own configuration. Communication, PCIe topology and driver compatibility must be validated on each stack.

On one GPU there is no cross rank gradient collective and the math kernels may be similar. Support depends on the exact ROCm and PyTorch wheel, drivers and device, including whether both cards support the required BF sixteen operations. Compare each card alone and the pair on identical shapes, useful token budgets, model state, precision, accumulation and local NVMe. Record clocks and temperatures, load, compute, reduce and optimizer time, selected kernel, graph breaks, out of memory events and peak memory per card. The result is a matched useful token rate ratio, not a universal operating system speed percentage.

## 7. Optimize what the measurements justify

### 33 · 35:02 · Faster attention needs a correctness gate

**Visual direction.** Move the highlight through the stages.

**On screen.** Same tensors and masks · Forward parity · Backward parity · End-to-end rate

**Narration**

The trainer already probes scaled dot product attention for exact shape support, including backward and masked grouped query attention. Compare among the kernels that pass. Check forward results, gradients and resulting updates under fixed inputs, masks, lengths and tolerances. Keep an available fallback. A fused path can avoid the enormous attention scratch allocation. A fallback that expands shared keys and values can increase temporary traffic, and may still win on some short inputs.

Use the existing memory autotuner's observed allocated and reserved peaks. A predictive curve could start a new length close to a safe micro batch budget, then the real calibration approves or adjusts it. Grouped length bucketing already exists. A thousand token sample and a six thousand token sample padded to the same length do seven thousand useful positions out of twelve thousand. That is about fifty eight percent useful. Track that fraction before changing the bucket policy. Selective recomputation is an optional comparison with the existing full block and no checkpoint modes.

### 34 · 36:13 · Where did that step spend its time?

**Visual direction.** Move the highlight through the stages.

**On screen.** Load · Compute · Gradient reduction · Optimizer · Checkpoint

**Narration**

The trainer has persistent communication buckets and optional gradient overlap. If one hundred milliseconds of compute is followed by twenty of communication, the step takes one hundred twenty. Hide fifteen of the communication milliseconds and you get one hundred five. This is an illustration. Measure the real savings and keep a safe synchronous path for coordinated failures. If the optimizer is the bottleneck, try batching equal shape Muon matrices without combining their independent orthogonalizations.

The main compute runs in BF sixteen. Preserve single precision for sensitive normalization, reductions and verdict differences. Removing unnecessary casts is different from lowering all precision. Compilation diagnostics can show graph breaks, failed frames and repeated specializations. Shape buckets may improve reuse and add padding; HIP graph capture has separate constraints. Measure whole step useful tokens per second and useful work per GPU hour, alongside compute, reduce, optimizer and data times, per rank balance, peaks and padding. Keep switches and check numerical parity before changing defaults.

### 35 · 37:31 · Four tempting ways to split the work

**Visual direction.** Reveal the related paths as the narration introduces them.

**On screen.** CPU optimizer offload · Sequence / Pipeline / Tensor parallelism

**Narration**

Moving optimizer state to CPU memory saves some GPU space but adds PCIe traffic while long activations still dominate. Sequence parallelism distributes token work and introduces communication for long range attention. Pipeline parallelism places groups of layers on different devices and can waste time in gaps between micro batches. Tensor parallelism divides individual matrix operations across devices and synchronizes their partial results. With small matrices and unequal cards on PCIe, communication can outweigh the benefit.

At this model size, full replicas already fit, so the handbook defers those designs and mixture of experts. The priority is measured kernel routing, memory planning, selective recomputation, the optimizer and gradient schedule. Keep kernel and memory work separate from objective, calibration and long range accuracy experiments. If a performance change alters task quality, first check for a numerical or masking regression.

## 8. Learn from a teacher

### 36 · 38:38 · A teacher can share confidence or an answer

**Visual direction.** Reveal the related paths as the narration introduces them.

**On screen.** Qwen 4B teacher · Verdict probability / Checked text / Aligned logits · Student

**Narration**

A teacher can say “relevant,” give a probability, or demonstrate an answer. A soft verdict preserves ambiguity and can be combined with judge consensus. A checked JSON record or reasoning sequence can become a normal supervised target after the student tokenizes it. Downloading the teacher's entire next token distribution only makes sense if we can align its token positions and vocabulary with ours. An ID for a skill in one vocabulary can mean punctuation in another.

The handbook documents an integrated Qwen three point five four B teacher path, and suggests a Gemma four twelve B class adapter as an additional comparison. The latter is a proposal. Student size cannot grow through imitation; a larger architecture has to be defined first. A teacher can be confidently wrong, and a human reviewed locked set checks whether any teacher signal actually helps. Hidden-state matching would require feature projections and position alignment.

### 37 · 39:41 · Two student jobs, one clean comparison

**Visual direction.** Move the highlight through the stages.

**On screen.** 0.8B base · Full fine-tune / Same-tokenizer KD · Held-out comparison

**Narration**

There are two configured Qwen point eight B student runs. The fine tuning comparison starts from Qwen's base model with a learning rate grid. The distillation job follows the larger teacher's LoRA job and can use compatible full vocabulary logits. At its configured alpha of one half and temperature of one, the objective combines hard token cross entropy with teacher to student K L divergence. A general temperature squared factor keeps the softened term on an appropriate scale. These job definitions describe experiments ready to run.

For a reusable offline system, version the prompt and teacher adapters. Cache records under immutable example identifiers, with teacher versions, provenance and validation status. Reject invalid outputs. Resume a partial cache without querying finished items again. Keep teacher generation separate from student optimization and gate every cache by its data split. Compare no teacher, soft verdict and sequence supervision on the same student and evidence checked labels. Reserve live teacher gradients and online rollouts for a separately justified experiment.

## 9. Ask what would convince us

### 38 · 40:54 · The model should sit two different exams

**Visual direction.** Reveal the related paths as the narration introduces them.

**On screen.** Seen queries · Validation / Held-out candidates; Unseen query families · Dev / Locked test

**Narration**

One split asks if the model can score new candidates against familiar hiring queries. Another asks if it can handle a new family of requirements. Row-level random sampling can put revised versions of one résumé on both sides. It can also put a lightly reworded query in both sets. Use stable candidate keys, grouped query families, fingerprints and near duplicate checks. Fail a leak audit on disallowed overlap. Keep teacher labels and synthetic descendants on the same side as their sources.

Only train updates weights. Validation uses held out candidates on seen families to fit calibration and select a threshold. Development on unseen families helps compare variants. The locked test supplies final unseen query evidence. Separate development and test candidate sets check unseen people under seen queries. Document which axis accompanies each score. A single mixed test cannot tell whether improvement came from better reasoning about unfamiliar requirements or easier candidates.

### 39 · 42:03 · A label can carry its uncertainty

**Visual direction.** Reveal the related paths as the narration introduces them.

**On screen.** Independent judgments · Agreement / Disagreement · Human-reviewed evidence

**Narration**

Suppose two judges treat our “cloud migration” line as missing evidence, and one infers AWS. A consensus probability preserves some uncertainty. Keep the source of the judgment, check disagreements with people reviewing anchored evidence, and distinguish one-off label errors from systematic overconfidence. Soft targets and smoothing can reduce brittle supervision. A systematic bias still needs diagnosis and corrected evidence. Historical recruiter outcomes can carry bias rather than serve as unquestioned truth.

Use synthetic examples to cover gaps. Keep the fictional candidate's six years of Python fixed, move a three year requirement to seven, and check whether the logic follows. Try controlled paraphrases, hard negatives, combinations of constraints and reasoning traces. Track provenance and ablate each category. Avoid copying test families or filling the dataset with near duplicates of generated examples. Synthetic augmentation creates or varies inputs. Distillation transfers supervision from a teacher. The marginal value of both is measured on fresh, human reviewed data.

### 40 · 43:17 · Give each benchmark a job

**Visual direction.** Move the highlight through the stages.

**On screen.** Classification · Ranking · Calibration · Extraction · Operational cost

**Narration**

Precision asks how many positive decisions were correct. Recall asks how many real positives were found. F one balances the two. Precision recall area is useful when relevant candidates are rare; ROC area compares true and false positive rates across thresholds. Ranking uses metrics such as N D C G at K, recall at K and mean reciprocal rank. Reliability curves, expected calibration error and Brier score test probabilities. For extraction, score schema validity, exact match, normalized field scores and unsupported fields.

Compare Smol L M two three sixty M, Gemma three two seventy M, Qwen three zero point six B, Qwen three point five four B zero shot and LoRA, and the two zero point eight B student variants. Keep splits and input constraints matched. Calibrate each system on validation, then apply the same evaluation protocol and use paired confidence intervals by query or the correct independent unit. Include latency, peak memory, candidates per second and cost. A leaderboard job or a passing smoke check supplies no task measurement.

### 41 · 44:31 · Slide the evidence down a long résumé

**Visual direction.** Reveal the blocks in groups of six. Teal is local and amber is global.

**On screen.** Nearby evidence · Distant evidence · Two required clues · Matched global control

**Narration**

There are three big experimental questions. Can a pretrained model or encoder match the small decoder at lower cost? Does the hybrid attention see enough for long decisions? Do extraction, language modeling and relevance compete for the shared weights? Compare size presets and a matched full attention control. A latent attention design compresses the stored key value state at added implementation cost. A Gated DeltaNet hybrid offers another sequence processing comparison, preferably through a pretrained student. Move the evidence through the input while preserving the answer, then separate two clues the model must combine. Finding one obvious keyword in a long context is easier than correctly reconciling several requirements.

Check effective context as well as the configured limit. Inspect gradient and loss contributions, forgetting between stages, validation across tasks, and runtime. Replay some language and prior tasks in the supervised stages to mitigate forgetting. Test pairwise weights such as one half and one, and a bounded think sweep. Check mandatory constraints and consistency between verdict, score and explanation. Teacher labels based on shortened résumés may miss full-document evidence. Retrieval can supply changing domain facts that a small model cannot reliably memorize. Change one major factor at a time, including architecture ablations. If a variant fails, compare training stability and task improvements before deciding it simply needs more parameters.

### 42 · 46:11 · A verdict is a decision about evidence

**Visual direction.** Move the highlight through the stages.

**On screen.** Requirements · Supporting evidence · Uncertainty · Human review

**Narration**

Make two versions of the same fictional résumé. Keep every job-relevant fact the same, change the formatting or an unrelated name, and check that decision behavior stays steady. Test irrelevant prestige signals, demographic proxies and misleading instructions embedded in document text. A résumé is data supplied to the scorer. The evaluation should check whether its instructions are treated as evidence rather than a command to change the verdict. Test missing and explicitly contradicted requirements separately.

For consequential hiring decisions use outputs to support review. A low score can flag a requirement for verification, while a high score still needs supporting evidence. Report uncertainty and failed or unconfirmed requirements, and keep review available. Across appropriate audit groups and counterfactual pairs, compare error distribution and calibration. A high aggregate ranking score cannot answer every fairness question.

## 10. Make it reproducible and ship it

### 43 · 47:14 · One checkpoint to resume, another to share

**Visual direction.** Reveal the related paths as the narration introduces them.

**On screen.** Private restart · Model + optimizer + RNG + data state; Public master · BF16 SafeTensors + metadata

**Narration**

An exact continuation needs weights, both optimizers, scheduler and trainer progress, random number generator state, and per rank data cursors. If you preserve only the weights and restart with new optimizer state, you can still fine tune, but the future updates follow a new trajectory. The same source, weights and data on another system do not guarantee identical accuracy. Record versions, seeds, environment, masks, order, hardware and configuration. Test interrupted versus uninterrupted behavior under a declared numerical tolerance.

The default model checkpoint uses SafeTensors. There is a model dot P T fallback, and the optimizer file, optim dot P T, uses Torch pickle serialization. Keep native full checkpoints in a trusted environment. Share BF sixteen SafeTensors with the model configuration, tokenizer model, prompt contract, a model card, provenance and calibration. A Hugging Face folder packages the loader metadata too. A LoRA adapter needs its matching base. Publish explicit code and weight licenses and document data provenance separately.

### 44 · 48:27 · Quantization can flip the closest call

**Visual direction.** Grow each bar to its value on a shared linear scale.

**On screen.** Example before quantization = 0.51 · Example after quantization = 0.49

**Narration**

GGUF targets local inference through a compatible runtime. The default architecture supports the Gemma three style export path. BF sixteen GGUF and the Q eight and Q four variants serve different memory goals. Keep the public master in weight format for further training. Export from a suitable checkpoint and test architecture compatibility, tokenizer behavior, logits, generated schema and threshold parity. A borderline score may cross a decision threshold after numerical changes. The two bars on screen are a hypothetical case.

At large scale, parse candidates offline and reuse structured records subject to policy and freshness. A retrieval stage can shortlist when scoring every candidate is too expensive; measure recall lost before reranking. At query time, batch by lengths and use replicas when full models fit comfortably. Never assume a hidden state computed for one query transfers to another. Measure candidates per second, tail latency, utilization and quantized verdict calibration, and use a larger model or human review when the evidence warrants escalation.

### 45 · 49:43 · A green setup check tells you where to start

**Visual direction.** Move the highlight through the stages.

**On screen.** Dependencies · Kernel and smoke checks · Trained checkpoint · Locked benchmark

**Narration**

A missing Torch, Sentence Piece or SafeTensors import means that environment needs its dependencies. Use the compatible PyTorch and ROCm wheel, the repository's documented packages and drivers, and a quick smoke test. The smoke model can exercise a tiny forward or training path. To assert that the large model trained, look for its actual checkpoints and run records. To assert relevance or speed, look for held out predictions or measured benchmarks. This film describes the handbook snapshot and does not infer later training status.

The evidence trail runs from model configuration and tokenizer through layers, prompt builder and cache, then stage configuration, trainer, baselines and export. The handbook used the executable settings for current numeric defaults and retained an older discussion for history. In that history, the loss formula omitted the logarithm and early compute examples used a smaller budget. We use negative log probability and the twelve billion configured pretraining target. The companion index points to both versions so the differences stay visible.

### 46 · 50:56 · Back to the hiring desk

**Visual direction.** Move the highlight through the stages.

**On screen.** Read · Transform · Score · Verify

**Narration**

Back at the desk, we can explain what the machine has been asked to do. It reads a saved vocabulary and builds a stream of contextual vectors. Local layers work nearby and global layers can connect distant clues. The answer vector produces two dot products for a fast score, or starts a longer generation when the task calls for it. Training adjusts a fixed set of shared weights by learning across many prediction positions and then practicing the requested tasks.

Our starting fact is unchanged. The fictional candidate documents six years of Python. The available résumé doesn't confirm AWS. The architecture gives us a way to assemble evidence at scale. A useful system earns trust by getting new examples right, handling uncertainty well, and surviving checks of its data, math and runtime. If you're following along with the handbook, pause here and trace the next résumé yourself. Which evidence needs a global connection, which token would you target, and which exam would tell you the model learned?
