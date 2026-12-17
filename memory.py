import string
import math
from embed import embed_document, embed_query

FILLER_WORDS = {"a", "an", "the", "and", "or", "but", "if", "then", 
                "so","of", "to", "in", "on", "at", "by", "for", "from", 
                "with", "about", "as","into", "over", "after", "before", 
                "under", "again","is", "am", "are", "was", "were", "be", 
                "been", "being","do", "does", "did", "doing", "have", "has", 
                "had", "having","can", "could", "will", "would", "should", 
                "may", "might", "must", "shall","i", "me", "my", "we", "our", 
                "you", "your", "he", "him", "his", "she", "her","it", "its", 
                "they", "them", "their","this", "that", "these", "those", 
                "there", "here","what", "which", "who", "whom", "whose", "when", 
                "where", "why", "how","much", "many", "any", "some", "no", "not", 
                "only", "just", "also", "too","very", "more", "most", "than","s", 
                "t", "d", "ll", "re", "ve", "m", "don", "didn", "isn", "wasn", 
                "aren", "won",}

def data(filename):
    with open(filename) as f:
        data_list = []
        for line in f:
            data_list.append(line.strip('\n'))

        return data_list

# Abit weird but I feel this might be useful, dont even know if this is right but sounds right, nope doesnt work with the other function
def cumulativeMean(sum, n):
    if (n == 1): return sum

    return (sum * (n - 1) / n)

def calculateMeanFromList(node_list_w_score):
    sum = 0
    for nscore in node_list_w_score:
        sum += nscore[1]

    return sum / len(node_list_w_score)

def removeInaccurateNode(list, new_node_w_score, sd):
    added = False
    if (not len(list)):
        list.append(new_node_w_score)
        return
    
    for i in range(len(list) - 1,0):
        if(abs(list[i][1] - new_node_w_score[1]) < sd):
            if (list[i][1] < new_node_w_score[1]):
                list.insert(i+1, new_node_w_score)
                added = True
        else:
            list.pop(i)

    
    if (not added): list.insert(0, new_node_w_score)
    

class Node:
    def __init__(self, line, type="", date_in=0, date_out=0):
        self.original = line
        self.words = set()
        self.type = type
        self.date_in = date_in
        self.date_out = date_out
        self.embed_vector = None
        self.curr_correlation = 0
        self.link_list = []
        words = self.createWordSet(line)

    def createWordSet(self, line):
        for word in line.split(' '):
            word = word.lower()
            word = word.strip(string.punctuation)
            if(not word.isalnum()):
                for symbol in string.punctuation:
                    if (symbol in word):
                        word = word.replace(symbol, ' ')

                self.words.update(word.split())

            
            else: 
                self.words.add(word)

        self.words -= FILLER_WORDS

#Designed to have no direction
class Link:
    def __init__(self,node1, node2, link_weight = 0.5):
        self.node_pair = (node1,node2)

        # Give append itself to the nodes but give a unique index?
        node1.link_list.append(self)
        node2.link_list.append(self)

        self.weight = link_weight

    def get_connected_node(self, node):
        find_index = abs(1 - self.node_pair.index(node))
        return self.node_pair[find_index]

    def decay(self):
        self.weight = self.weight * 0.95

    def strengthen(self):
        self.weight += (1 - self.weight) * 0.2

class NodeMemory:
    def __init__(self, data_list=None):
        self.word_dict = {}
        self.node_list = []
        self.link_list = []
        self.link_list_used = []
        self.today_node_context = []
        self.c_mean = 0
        self.pop_sd = 0
        self.best_totals = 0
        self.num_best_nodes = 0
        self.best_nodes = set()
        if(data_list!= None): self.dataToNodes(data_list)
        return

    def addNode(self, line, type="", date_in=0, date_out=0):
        new_node = Node(line, type, date_in, date_out)
        # Check if it is not a probing node
        if (type != "probe"):
            for word in new_node.words:
                if (word in self.word_dict):
                    self.word_dict[word] += 1
                else:
                    self.word_dict[word] = 1

            new_node.embed_vector = embed_document(line)

            # check its correlation and add linkage
            self.correlationLink(new_node)

            self.node_list.append(new_node)

        return new_node

    # Run when Memory is made and every night to get constant Mean
    def caluclateCMean(self):
        if (self.num_best_nodes != 0):
            self.c_mean = self.best_totals / self.num_best_nodes

    # Run when Memory is made and every night to get Population SD
    def calculatePopSD(self):

        numerator = 0
        for node in self.best_nodes:
            numerator += (node.curr_correlation - self.c_mean)**2

        self.pop_sd = math.sqrt(numerator/len(self.node_list))

    # This shit is O(n^2) ...Man
    def calculateMatch(self,questionNode, node_dict, question_weight):

        for node in node_dict:
            for word in node.words & questionNode.words:
                node_dict[node] += self.weight(word)
            node_dict[node] /= question_weight
    
    # Use add node to add to node_list
    def dataToNodes(self, data_list):
        for line in data_list:
            # Create and add nodes to the nodelist
            self.addNode(line)

    # Get weight of word
    def weight(self, word):
        base = self.word_dict.get(word)
        if(base == None): base = 1

        return 1 / base;

    # Check node and correlation with exisiting nodes
    def correlationLink(self, new_node):
        actual_correlation = -1

        # Get the rarity of these words themselves
        new_node_weight = 0
        for word in new_node.words:
            new_node_weight += self.weight(word)

        # If it is the first, don't bother, leave its link empty.
        if (not len(self.node_list) == 0):
            # Now there are links, we loop first to see the highest correlation and store the node at the same time.
            best_correlation = self.c_mean

            #reset to 0 once a new higher score is found
            list_of_similar_correlation = []

            for node in self.node_list:
                match_score = 0

                # Calculate the node correlation
                for word in node.words & new_node.words:
                    match_score += self.weight(word)

                #Save its actual correlation with the rest
                actual_correlation = match_score / new_node_weight

                # Save it into the new_node
                new_node.curr_correlation = actual_correlation

                # We try embedding here
                embed_score = float(node.embed_vector @ new_node.embed_vector)
                if (embed_score + actual_correlation * (1 - embed_score) >= 0.71):
                    list_of_similar_correlation.append(node)
                    best_correlation = actual_correlation
                    self.best_totals += best_correlation
                    self.num_best_nodes += 1
                    self.best_nodes.add(node)
                    self.link_list.append(Link(node,new_node, embed_score))

            return actual_correlation

    # Best match of the question
    def getBestMatch(self, line, date_in=0, type="ask", bestmatch=3):
        # Split into words || Actually we can this into a node as well,
        # that way we can save this as something to be consolidated as well?

        question_node = self.addNode(line, type, date_in) # New Node
        question_embed = None
        question_weight = 0
        for word in question_node.words:
            question_weight += self.weight(word)

        nodes_with_score = []
        nodes_without_score = []
        chosen_mean = 0

        #TODO: Somewhere here prepare for strengthening Links
        #Note: I am getting abit of a chicken or the egg moment... I need SD and Mean to know which link to use...
        
        # TODO: Fast Lane
        # Check if it was sorted before, if no we will check every 0.5 weight there is
        # This is to all go to the long search if there is no sort yet
        link_to_check = []
        nodes_to_check = {}
        if (self.c_mean and self.pop_sd):
            min_to_check = bestmatch
            strongest_link = self.link_list[0]
            for link in self.link_list:

                # Just add the first as its already sorted
                if (len(nodes_to_check) == 0):
                    link_to_check.append(link)
                    nodes_to_check[link.node_pair[0]] = 0
                    nodes_to_check[link.node_pair[1]] = 0
                    min_to_check -= 1

                # Now check, if its the same just keep going until 3 and if 3 is still too little, keep going and stop when it is different
                else:
                    # Since it is sorted, the first link is the strongest link
                    if(link.weight <= strongest_link.weight):

                        # We check if the min to check is done already
                        if (link.weight < strongest_link.weight) & (min_to_check == 0):
                            break

                        # Else we keep adding if the link is the same weight.
                        nodes_to_check[link.node_pair[0]] = 0
                        nodes_to_check[link.node_pair[1]] = 0
                        min_to_check -= 1

            #Calculate match using chosen nodes
            self.calculateMatch(question_node, nodes_to_check, question_weight)    

            for node, match_value in nodes_to_check.items():
                if (match_value > self.c_mean):
                    # A little dumb but lets try this, if the node to be added is too diff, we check it against the chosen already
                    # If its more than expected sd then we toss out the lowest
                    # TODO: This dumb idea
                    nodes_with_score.append((node,match_value))


        # Calculate mean for the current chosen
        

        # TODO: Careful Lane
        if (chosen_mean < self.c_mean): 
            for node in self.node_list:
                match_value = 0
                if node not in nodes_to_check and len(nodes_with_score) < 3:
                    for word in node.words & question_node.words:
                        match_value += self.weight(word)

                    match_value /= question_weight

                    if (match_value > self.c_mean and match_value > chosen_mean):
                        # I want to check if the deviation within the chosen list is too big, if so then remove the
                        # the ones that dont match the sd of the highest
                        removeInaccurateNode(nodes_with_score, (node, match_value), self.pop_sd)
                        chosen_mean = calculateMeanFromList(nodes_with_score)

        # This is stupid, I just need the nodes thanks
        for node_pair in nodes_with_score:
            nodes_without_score.append(node_pair[0])

        # Append the question as a context to be kept in consolidation
        if (type != "probe"): self.today_node_context.append(question_node)

        # Now we hop?
        hopped_node = []
        hopped_score = []

        # Ensure there is no neverending loop
        checked_node = []
        question_link = {}

        for node_score in nodes_with_score:

            # Don't check again
            if (node_score[0] in checked_node):
                continue

            # If there is no nodes no check thanks
            if (len(node_score[0].link_list) == 0 ):
                continue

            # This loop finds the thickest line we will check for this node
            for link in node_score[0].link_list:

                # First we check against c_mean to see if it is worth
                if (link.weight >= self.c_mean):

                    # From this link we find the node it contains
                    linked_node = link.get_connected_node(node_score[0])

                    # So we don't check again later
                    checked_node.append(node_score[0])
                    
                    if (linked_node.type == "ask"):
                        # Add to check later | I'll leave as 0 for now
                        nodes_with_score.append((linked_node,0))

                        # Save the link's weight it come from, I will use that to check if the linked nodes it came from is worth checking
                        question_link[linked_node] = link.weight

                        # Move on for now
                        continue

                    # Doesn't affect if it wasnt from the ask
                    multiplier = 1

                    # Now we check if it came from a checked ask
                    if (question_link.get(node_score[0]) is not None):
                        multiplier = question_link.get(node_score[0])
                    
                    # Check node word weight ratio
                    link_node_weight = 0
                    for word in linked_node.words & question_node.words:
                        link_node_weight += self.weight(word)

                    link_node_weight /= question_weight

                    if (question_embed is None): question_embed = embed_query(line)

                    # Now we check if it is worth to take it | Have a multiplier for ask
                    correlation_qna = float(question_embed @ linked_node.embed_vector)
                    fuzzy_relation = (correlation_qna + (1 - correlation_qna) * link_node_weight) * multiplier
                    
                    if (fuzzy_relation * link.weight > self.c_mean):
                        # Add the node to hopped and link to used.
                        hopped_node.append(linked_node)
                        hopped_score.append(fuzzy_relation)
                        if (type != "probe"): self.link_list_used.append(link)

        for i in range(0,len(hopped_node)):
            if hopped_node[i] not in nodes_without_score:
                nodes_with_score.append((hopped_node[i],hopped_score[i]))

        # Clean and remove the asks
        filtered_list = []
        for node_score in nodes_with_score:
            if (node_score[1] != 0 ):
                filtered_list.append(node_score)

        return ((question_node ,filtered_list))
    
    # Nightly Consolidation for handling the Link strengthening and reduction.
    # What this needs to do is sort the links, calculate the Mean and SD.
    # I make a change here, I wont limit to 3 links. I will require at least 3 links to be checked so this will prove to get faster over time.
    def nightlyConsolidation(self):
        # Calculate the constant mean for the whole memory
        self.caluclateCMean()

        # Calculate the population standard deviation for the memory
        self.calculatePopSD()

        # Strengthen and Decay links
        for link in self.link_list_used:
            link.strengthen()

        self.link_list_used.clear()

        for link in self.link_list:
            link.decay()
  
        # Sort the links by their weight
        self.link_list = sorted(self.link_list, key=lambda link: link.weight, reverse=True)
    
    # write to file

    # read from file

# --- viewer export (added by Fabi at his request, 13 Dec): writes view/graph.json for view/graph.html ---
# It only READS the memory: node ids are positions in node_list, each link is written once.
def export_graph(node_memory, texts, path="view/graph.json", label=""):
    import json
    index = {id(node): i for i, node in enumerate(node_memory.node_list)}
    nodes = [{"id": i, "text": texts[i] if i < len(texts) else "", "links": len(node.link_list)}
             for i, node in enumerate(node_memory.node_list)]
    seen, links = set(), []
    for node in node_memory.node_list:
        for link in node.link_list:
            if id(link) in seen:
                continue
            seen.add(id(link))
            a, b = link.node_pair
            if id(a) in index and id(b) in index:
                shared = sorted(a.words & b.words)
                row = {"a": index[id(a)], "b": index[id(b)], "w": round(link.weight, 4),
                       "shared words": shared,
                       # the correlation of the two notes, worked out NOW with today's word counts
                       # (it can differ from the score at the moment the link was made: counts grow)
                       "score now": round(sum(node_memory.weight(word) for word in shared), 4)}
                # any other plain field he puts on a Link (a score, a reason, a date...) is shown too
                for key, value in vars(link).items():
                    if key not in ("node_pair", "weight") and isinstance(value, (int, float, str, bool)):
                        row[key] = value
                links.append(row)
    with open(path, "w") as f:
        json.dump({"label": label, "nodes": nodes, "links": links}, f, indent=1)
    print("Wrote {0}: {1} nodes, {2} links".format(path, len(nodes), len(links)))

def main():
    dataset = data("notes.txt")
    print ("Added {0} lines\n".format(len(dataset)))

    print ("Creating Node Memory")
    node_memory = NodeMemory(dataset)

    # for the viewer (view/graph.html)
    export_graph(node_memory, dataset, label="notes.txt, his first linking rule")

    #print(nodeMemory.node_list[-1].words)
    for node in node_memory.node_list:
        print (node.words)

    for word, count in node_memory.word_dict.items():
        print ("{0}: {1}".format(word,count))

    best_match = node_memory.getBestMatch("What is the home server called?",4)

    print("Chosen Nodes:\n-------------------")
    for i,x in best_match:
        print("{0}\nScore: [{1}]\n".format(node_memory.node_list[i].words,x))

#main()
