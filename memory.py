import string

def data(filename):
    with open(filename) as f:
        dataList = []
        for line in f:
            dataList.append(line.strip('\n'))

        return dataList
    
class Node:
    def __init__(self, line):
        self.words = set()
        self.date_in = 0
        self.date_out = 0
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

class NodeMemory:
    def __init__(self, data_list):
        self.word_dict = {}
        self.node_list = []
        self.today_node_context = []
        self.dataToNodes(data_list)
        return

    def addNode(self, line):
        new_node = Node(line)
        for word in new_node.words:
            if (word in self.word_dict):
                self.word_dict[word] += 1
            else:
                self.word_dict[word] = 1
        return new_node

    # Use add node to add to node_list
    def dataToNodes(self, data_list):
        for line in data_list:
            # Create and add nodes to the nodelist
            self.node_list.append(self.addNode(line))

    # Get weight of word
    def weight(self, word):
        base = self.word_dict.get(word)
        if(base == None): base = 1

        return 1 / base;

    def getBestMatch(self, line, bestmatch=3):
        # Split into words || Actually we can this into a node as well,
        # that way we can save this as something to be consolidated as well?
        new_node = Node(line) # New Node
        nodes_with_score = ()
        print ("Score")
        print ("--------------------")
        # Check which nodes match up against this (Default 3)
        node_count = 0
        for node in self.node_list:
            match_score = 0
            for word in node.words & new_node.words:
                match_score += self.weight(word)

            #Add node index and score to tuple
            nodes_with_score += (node_count,match_score),
            print ("Node {0}: {1}".format(node_count,match_score))

            node_count += 1


        # Append the question as a context to be kept in consolidation
        self.today_node_context.append(new_node)
        nodes_with_score = sorted(nodes_with_score, key=lambda node: node[1], reverse=True)
        return nodes_with_score[:bestmatch]
    
    # write to file

    # read from file

def main():
    dataset = data("notes.txt")
    print ("Added {0} lines\n".format(len(dataset)))

    print ("Creating Node Memory")
    node_memory = NodeMemory(dataset)

    #print(nodeMemory.node_list[-1].words)
    for node in node_memory.node_list:
        print (node.words)

    for word, count in node_memory.word_dict.items():
        print ("{0}: {1}".format(word,count))

    best_match = node_memory.getBestMatch("What is the home server called?",4)

    print("Chosen Nodes:\n-------------------")
    for i,x in best_match:
        print("{0}\nScore: [{1}]\n".format(node_memory.node_list[i].words,x))

main()
